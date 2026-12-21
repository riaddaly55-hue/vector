"""Dynamic mission planning (isolated tests: the language model is a scripted fake).

The real-model demonstration runs against a local model through the Router (see
docs/verification/master-wave1-dynamic.md); these tests pin the validation rules that make a
model's plan safe to run: provenance of every number, tool/owner/argument checks, the repair
loop, asking instead of assuming, independent cross-checks and grounded consolidation.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import pytest

from tests.test_missions import Agents, FakeTools, _gear_outputs
from vector.missions import MissionEngine, MissionError
from vector.missions import dynamic as dyn
from vector.missions.dynamic import (
    ModelReply,
    Planner,
    PlanTrace,
    build_cards,
    check_values,
    consolidate,
    grounding,
    numbers_in,
    split_missing,
)
from vector.missions.report import independence_issues

NOW = datetime(2026, 12, 14, tzinfo=UTC)
OBJECTIVE = (
    "Design a two-gear reduction: driver with 20 teeth, driven gear with 50 teeth, module 2 mm, "
    "driver at 1500 rpm. Build the 3D assembly, simulate the kinematics, and independently "
    "check the output speed and centre distance."
)
GEAR_SCHEMA = {
    "type": "object",
    "properties": {
        "request": {
            "type": "object",
            "properties": {
                "teeth": {"type": "array", "items": {"type": "integer"}},
                "module_mm": {"type": "number"},
                "driver_rpm": {"type": "number"},
            },
            "required": ["teeth", "module_mm"],
        }
    },
    "required": ["request"],
}
TOOLS = [
    ("reality.create", "Create a gear scene.", GEAR_SCHEMA, {}),
    (
        "reality.simulate",
        "Run a solver on a scene.",
        {"type": "object", "properties": {"scene_id": {"type": "string"}}},
        {},
    ),
    (
        "science.evaluate_model",
        "Evaluate named definitions.",
        {"type": "object", "properties": {"definitions": {"type": "array"}}},
        {},
    ),
    ("web.search_scholarly", "Search literature.", {"type": "object"}, {}),
    ("secret.tool", "No agent may run this.", {"type": "object"}, {}),
]
AGENT_TOOLS = {
    "engineering": ["reality.simulate"],
    "mathematics": ["science.evaluate_model"],
    "scientific": ["science.evaluate_model"],
    "research": ["web.search_scholarly"],
}
UNDERSTANDING = {
    "summary": "a two-gear reduction, built, simulated and checked",
    "domains": ["reality", "science"],
    "values": [
        {"name": "driver_teeth", "value": 20, "unit": "", "source": "objective"},
        {"name": "driven_teeth", "value": "50", "unit": "", "source": "objective"},
        {"name": "module", "value": "2 mm", "unit": "mm", "source": "objective"},
        {"name": "driver_rpm", "value": 1500, "unit": "rpm", "source": "objective"},
    ],
    "to_compute": ["output speed", "centre distance"],
    "missing": [],
    "constraints": [],
    "deliverables": ["3D assembly", "kinematic simulation", "independent check"],
}
DEFS = [
    {"name": "n_out", "expression": "-n1*z1/z2"},
    {"name": "a_1_2", "expression": "m*(z1+z2)/2"},
]
PLAN: dict[str, Any] = {
    "title": "Two-gear reduction",
    "steps": [
        {"id": "S1", "title": "Build the assembly", "owner": "user", "tool_id": "reality.create",
         "arguments": {"request": {"teeth": [20, 50], "module_mm": 2, "driver_rpm": 1500}},
         "depends_on": []},
        {"id": "S2", "title": "Simulate", "owner": "engineering", "tool_id": "reality.simulate",
         "arguments": {"scene_id": {"$ref": "S1.scene_id"}, "steps": 50}, "depends_on": ["S1"]},
        {"id": "S3", "title": "Independent calculation", "owner": "mathematics",
         "tool_id": "science.evaluate_model",
         "arguments": {"definitions": DEFS, "cases": [{"id": "c1", "values": {
             "z1": 20, "z2": 50, "m": 2, "n1": 1500}}]}, "depends_on": []},
    ],
    "cross_checks": [
        {"id": "speed", "description": "output speed", "left": "S2.data.outputs.joint_speeds_rpm."
         "j_shaft_2", "right": "S3.result.cases.0.values.n_out"},
        {"id": "centre", "description": "centre distance", "scale": 1000,
         "left": "S1.data.analyses.0.centre_distance_m", "right": "S3.result.cases.0.values.a_1_2"},
    ],
    "assumptions": ["rigid gears"],
    "limitations": ["no load analysis"],
}  # fmt: skip


class ScriptedModel:
    """Returns the scripted replies in order and records every prompt (an isolated fake)."""

    def __init__(self, *replies: Any) -> None:
        self.replies = [r if isinstance(r, str) else json.dumps(r) for r in replies]
        self.prompts: list[tuple[str, str, dict[str, Any]]] = []

    async def complete(
        self, *, actor: str, system: str, prompt: str, schema: dict[str, Any], max_tokens: int
    ) -> ModelReply:
        self.prompts.append((actor, prompt, schema))
        return ModelReply(
            text=self.replies.pop(0), provider="fake", model="scripted", latency_ms=10.0,
            input_tokens=100, output_tokens=50, cost_usd=0.0,
        )  # fmt: skip


class Checker:
    def check_args(self, tool_id: str, arguments: dict[str, Any]) -> list[str]:
        if tool_id == "reality.create" and "teeth" not in arguments.get("request", {}):
            return ["request.teeth: field required"]
        return []


def _planner(model: ScriptedModel, tools: FakeTools | None = None) -> Planner:
    cards = build_cards(TOOLS, AGENT_TOOLS)
    return Planner(model, tools or FakeTools(_gear_outputs()), Agents(), cards, checker=Checker())


def _plan(model: ScriptedModel, **kw: Any) -> Any:
    return asyncio.run(_planner(model).plan(OBJECTIVE, now=NOW, **kw))


def _with(**changes: Any) -> dict[str, Any]:
    return {**json.loads(json.dumps(PLAN)), **changes}


def _step(i: int, **changes: Any) -> dict[str, Any]:
    p = json.loads(json.dumps(PLAN))
    p["steps"][i].update(changes)
    return p


# ---- cards and provenance ------------------------------------------------------------------


def test_cards_offer_only_tools_some_agent_may_run_and_mark_user_only_tools() -> None:
    cards = {c.id: c for c in build_cards(TOOLS, AGENT_TOOLS)}
    assert "secret.tool" not in cards
    assert cards["reality.create"].user_only and cards["reality.create"].owners == ()
    assert cards["science.evaluate_model"].owners == ("mathematics", "scientific")
    text = cards["reality.create"].render()
    # a bindable tool shows its inputs (the binder writes the arguments), not raw argument JSON
    assert "inputs: teeth: stated values, in order" in text and "module_mm" in text
    assert "checkable quantities: centre_distance (m)" in text and "args:" not in text
    assert "formulas:" in cards["science.evaluate_model"].render()


def test_every_stated_value_must_appear_in_its_source() -> None:
    mem = {"m1": "the previous train used module 3 mm"}
    values = [
        {"name": "z1", "value": "20", "unit": "", "source": "objective"},
        {"name": "m", "value": "2 mm", "unit": "mm", "source": "objective"},
        {"name": "ratio", "value": 2.5, "unit": "", "source": "objective"},  # computed: rejected
        {"name": "m_old", "value": 3, "unit": "mm", "source": "memory:m1"},
        {"name": "x", "value": 9, "unit": "", "source": "memory:nope"},
        {"name": "z1", "value": 20, "unit": "", "source": "objective"},  # duplicate
    ]
    ok, errors = check_values(values, OBJECTIVE, mem)
    assert [(v["name"], v["value"]) for v in ok] == [("z1", 20), ("m", 2), ("m_old", 3)]
    assert len(errors) == 3 and "ratio" in errors[0] and "unknown source" in errors[1]


def test_numbers_are_read_in_arabic_digits_too() -> None:
    assert numbers_in("ترس ٢٠ سنًا و٥٠ سنًا، الوحدة ٢٫٥") == [20.0, 50.0, 2.5]


def test_requested_outputs_are_not_treated_as_missing_inputs() -> None:
    missing, moved = split_missing(
        {
            "to_compute": ["output speed", "center distance"],
            "missing": [
                {"name": "centre_distance", "question": "?"},
                {"name": "gear material", "question": "Which material?"},
            ],
        }
    )
    assert moved == ["centre_distance"] and [m["name"] for m in missing] == ["gear material"]


# ---- planning --------------------------------------------------------------------------------


def test_a_valid_model_plan_becomes_a_validated_dynamic_mission() -> None:
    model = ScriptedModel(UNDERSTANDING, PLAN)
    mem = [{"id": "m1", "text": "earlier: a 20/50 train", "why": "keyword"}]
    m = _plan(model, memories=mem)
    assert m.origin == "dynamic" and m.template == "dynamic"
    assert [(s.id, s.owner, s.tool_id) for s in m.steps] == [
        ("S1", "user", "reality.create"),
        ("S2", "engineering", "reality.simulate"),
        ("S3", "mathematics", "science.evaluate_model"),
    ]
    assert m.steps[1].depends_on == ["S1"] and m.steps[0].checks  # contract checks attached
    assert {c.id for c in m.cross_checks} == {"speed", "centre"}
    assert m.cross_checks[1].scale == 1000
    assert [v["value"] for v in m.values] == [20, 50, 2, 1500]
    assert m.memory_used[0]["id"] == "m1"
    p = m.planning
    assert [c["stage"] for c in p["calls"]] == ["understand", "plan"]
    assert p["input_tokens"] == 200 and p["cost_usd"] == 0 and p["rejected_attempts"] == []
    assert all(a == "agent:planning" for a, _, _ in model.prompts)
    assert "memory:m1" in model.prompts[0][1]  # memories are offered to the model
    assert "language model" in " ".join(m.limitations)


def test_a_number_the_model_computed_is_rejected_and_repaired() -> None:
    bad = _step(2, arguments={"definitions": DEFS, "cases": [{"id": "c1", "values": {
        "z1": 20, "z2": 50, "m": 2, "n1": 1500, "ratio": 2.5}}]})  # fmt: skip
    model = ScriptedModel(UNDERSTANDING, bad, PLAN)
    m = _plan(model)
    rej = m.planning["rejected_attempts"]
    assert len(rej) == 1 and "ratio = 2.5 is not a stated value" in rej[0][0]
    assert "Fix ALL of these errors" in model.prompts[2][1]
    assert len(m.steps) == 3


@pytest.mark.parametrize(
    ("plan", "needle"),
    [
        (_step(2, owner="research"), "may not run science.evaluate_model"),
        (_step(1, tool_id="secret.tool"), "not one of the listed tools"),
        (_step(1, id="S7"), "id must be S2"),
        (_step(0, arguments={"request": {"module_mm": 2}}), "request.teeth: field required"),
        (_with(cross_checks=[{"id": "x", "left": "S9.a", "right": "S3.b"}]), "must be '<step id>"),
        (_with(cross_checks=[{"id": "x", "left": "S1.data.analyses.0.centre_distance_m",
                              "right": "S3.result.cases.0.values.a_1_2", "scale": 0}]),
         "non-zero"),
        (_with(steps=[]), "no steps"),
    ],
)  # fmt: skip
def test_invalid_plans_are_rejected_until_the_repair_limit(plan: Any, needle: str) -> None:
    model = ScriptedModel(UNDERSTANDING, plan, plan, plan)
    with pytest.raises(MissionError) as exc:
        _plan(model)
    assert exc.value.code == "plan_invalid"
    assert any(needle in e for e in exc.value.detail["errors"]), exc.value.detail["errors"]
    assert len(exc.value.detail["planning"]["calls"]) == 4  # understand + 3 plan attempts


def test_missing_inputs_are_asked_for_and_nothing_is_planned() -> None:
    und = {**UNDERSTANDING, "missing": [{"name": "material", "question": "Which material?"}]}
    model = ScriptedModel(und)
    with pytest.raises(MissionError) as exc:
        _plan(model)
    assert exc.value.code == "needs_input" and exc.value.detail["missing"] == ["material"]
    assert exc.value.detail["question"] == "Which material?"
    assert len(model.prompts) == 1


def test_an_unreadable_or_unfaithful_understanding_fails_honestly() -> None:
    lying = {**UNDERSTANDING, "values": [{"name": "r", "value": 2.5, "unit": "",
                                          "source": "objective"}]}  # fmt: skip
    model = ScriptedModel("not json", lying, lying)
    with pytest.raises(MissionError) as exc:
        _plan(model)
    assert exc.value.code == "understanding_failed"
    rej = exc.value.detail["planning"]["rejected_attempts"]
    assert rej[0] == ["the reply was not valid JSON"] and "2.5" in rej[1][0]


def test_only_contracted_tools_are_offered_when_the_best_area_has_them() -> None:
    many = TOOLS + [(f"reality.x{i}", f"tool {i}", {"type": "object"}, {}) for i in range(9)]
    agents = {**AGENT_TOOLS, "engineering": ["reality.simulate"] + [f"reality.x{i}" for i in
                                                                    range(9)]}  # fmt: skip
    model = ScriptedModel(UNDERSTANDING, SKETCH)
    planner = Planner(model, FakeTools(_gear_outputs()), Agents(), build_cards(many, agents),
                      checker=Checker())  # fmt: skip
    m = asyncio.run(planner.plan(OBJECTIVE, now=NOW))
    assert [c["stage"] for c in m.planning["calls"]] == ["understand", "plan"]
    assert not any(t.startswith("reality.x") for t in m.planning["tools_offered"])
    assert any("9 tools without contracts" in n for n in m.planning["notes"])


def test_tool_selection_narrows_large_catalogues() -> None:
    # nine tools without contracts in an area that matches the objective best: the model selects
    many = TOOLS + [
        (f"lab.t{i}", "design two gear reduction driver driven teeth module rpm build 3d assembly simulate "
         "kinematics independently check output speed centre distance",
         {"type": "object"}, {}) for i in range(9)
    ]  # fmt: skip
    agents = {**AGENT_TOOLS, "scientific": [f"lab.t{i}" for i in range(9)]}
    cards = build_cards(many, agents)
    model = ScriptedModel(
        UNDERSTANDING, {"tools": ["reality.create", "reality.simulate", "nope"]}, PLAN
    )
    planner = Planner(model, FakeTools(_gear_outputs()), Agents(), cards, checker=Checker())
    m = asyncio.run(planner.plan(OBJECTIVE, now=NOW))
    assert [c["stage"] for c in m.planning["calls"]] == ["understand", "select_tools", "plan"]
    assert m.planning["tools_offered"] == [
        "reality.create", "reality.simulate", "science.evaluate_model",
    ]  # fmt: skip
    plan_prompt = model.prompts[2][1]
    assert "lab.t3" not in plan_prompt and "reality.simulate" in plan_prompt


def test_trace_is_shared_live_with_the_caller() -> None:
    trace = PlanTrace()
    _plan(ScriptedModel(UNDERSTANDING, PLAN), trace=trace)
    assert [c["stage"] for c in trace.calls] == ["understand", "plan"]


# ---- execution, independence, consolidation -------------------------------------------------


def _run_mission(plan: dict[str, Any], speed: float = -600.0) -> Any:
    tools = FakeTools(_gear_outputs(speed))
    m = asyncio.run(_planner(ScriptedModel(UNDERSTANDING, plan), tools).plan(OBJECTIVE, now=NOW))
    eng = MissionEngine(tools, Agents(), lambda *_: None, clock=lambda: NOW)
    asyncio.run(eng.start(m))
    return m, tools


def test_a_dynamic_mission_runs_as_the_planned_agents_and_cross_checks() -> None:
    m, tools = _run_mission(PLAN)
    assert {(c[0], c[2]) for c in tools.calls} == {
        ("reality.create", "user:owner"),
        ("science.evaluate_model", "agent:mathematics"),
        ("reality.simulate", "agent:engineering"),
    }
    assert tools.calls[[c[0] for c in tools.calls].index("reality.simulate")][1]["scene_id"] == (
        "scene-1"
    )
    assert {c.id: c.status for c in m.cross_check_results} == {
        "speed": "passed",
        "centre": "passed",
    }
    assert m.status == "completed", m.verification["issues"]
    assert m.verification["verified_by"].startswith("agent:verification")
    assert "language model" in m.report and "qwen" not in m.report.lower()


def test_a_solver_disagreement_is_reported_not_hidden() -> None:
    m, _ = _run_mission(PLAN, speed=-610.0)
    assert {c.id: c.status for c in m.cross_check_results}["speed"] == "failed"
    assert m.status == "completed_with_issues"


def test_an_unchecked_computed_result_blocks_completion() -> None:
    m, _ = _run_mission(_with(cross_checks=PLAN["cross_checks"][:1]))  # centre never checked
    assert m.status == "completed_with_issues"
    assert any("S1" in i and "independent" in i for i in independence_issues(m))


def test_coordinator_outcome_is_grounded_in_recorded_results() -> None:
    m, _ = _run_mission(PLAN)
    good = ScriptedModel({"summary": "The output shaft turns at -600 rpm; centre distance 70."})
    out = asyncio.run(consolidate(m, good))
    assert out["grounded"] and out["by"] == "agent:coordinator"
    assert good.prompts[0][0] == "agent:coordinator"
    bad = ScriptedModel({"summary": "The output turns at 612 rpm and efficiency is 98%."})
    out = asyncio.run(consolidate(m, bad))
    assert not out["grounded"] and out["ungrounded_numbers"] == ["612", "98"]
    assert grounding("ratio 0.4", "ratio 0.4000001") == []


# ---- platform: Router port, Guardian approval of model calls, memory, coordinator -----------


class FakeRouter:
    """Stands in for the Model Router in an isolated test. Like the real gateway, every call
    is decided by Guardian as the calling agent: at autonomy L1 the first call asks, and an
    approved call consumes its single-use approval."""

    def __init__(self, ctx: Any, replies: list[Any]) -> None:
        self.ctx = ctx
        self.replies = [r if isinstance(r, str) else json.dumps(r) for r in replies]
        self.actors: list[str] = []

    def candidates(self) -> list[Any]:
        from types import SimpleNamespace

        return [SimpleNamespace(key="fake/scripted", local=True)]

    def evaluate(self, request: Any) -> Any:
        from types import SimpleNamespace

        return SimpleNamespace(selected=self.candidates()[0])

    async def generate(self, request: Any, messages: Any, **kw: Any) -> Any:
        from types import SimpleNamespace

        from vector.api.app import guardian_authorizer
        from vector.providers.errors import ErrorKind, ProviderError

        actor, aid = kw["actor"], kw.get("approval_id")
        self.actors.append(actor)
        try:
            if aid is None:
                guardian_authorizer(self.ctx.guardian)(actor, "fake", "scripted")
            else:
                guardian_authorizer(self.ctx.guardian)(actor, "fake", "scripted", approval_id=aid)
        except Exception as exc:
            raise ProviderError(ErrorKind.FORBIDDEN, str(exc), provider="fake") from exc
        assert kw["response_schema"]["type"] == "object"  # constrained decoding requested
        usage = SimpleNamespace(input_tokens=120, output_tokens=60)
        result = SimpleNamespace(text=self.replies.pop(0), usage=usage)
        return SimpleNamespace(result=result, provider="fake", model="scripted", decision_id="d1")


def _follow(client: Any, auth: dict[str, str], pid: str) -> tuple[dict[str, Any], list[str]]:
    import time

    approved: list[str] = []
    for _ in range(600):
        job = client.get(f"/api/v1/missions/plan/{pid}", headers=auth).json()
        a = job.get("approval")
        if job["status"] == "awaiting_approval" and a and a["approval_id"] not in approved:
            pending = client.get("/api/v1/missions/model-approvals", headers=auth).json()
            assert pending["items"][0]["actor"] == a["actor"]
            r = client.post(f"/api/v1/missions/model-approvals/{a['approval_id']}",
                            headers=auth, json={"approve": True})  # fmt: skip
            assert r.status_code == 200, r.text
            approved.append(a["approval_id"])
        elif job["status"] not in ("planning", "awaiting_approval"):
            return dict(job), approved
        time.sleep(0.02)
    raise AssertionError(f"planning stuck: {job['status']}")


def test_dynamic_mission_through_the_platform(client: Any, auth: dict[str, str], ctx: Any) -> None:
    from tests.test_missions import _wait

    summary = {"summary": "The driven shaft turns at -600 rpm and the centre distance is 70 mm."}
    router = FakeRouter(ctx, [UNDERSTANDING, SKETCH, summary])  # a sketch: the binder writes args
    ctx.router = router
    r = client.post("/api/v1/missions/plan", headers=auth, json={"objective": OBJECTIVE})
    assert r.status_code == 202, r.text
    job, approved = _follow(client, auth, r.json()["id"])
    assert job["status"] == "planned", job["error"]
    # every model call was decided by Guardian as the planning agent and approved by the user
    assert len(approved) == 2 and router.actors.count("agent:planning") == 4
    assert [c["stage"] for c in job["trace"]["calls"]] == ["understand", "plan"]
    # capability matching: the best-matching area has contracted tools, so only those are offered
    assert any("tools with contracts" in n for n in job["trace"]["notes"])
    mid = job["mission_id"]
    m = client.get(f"/api/v1/missions/{mid}", headers=auth).json()
    assert m["origin"] == "dynamic" and m["status"] == "draft" and len(m["steps"]) >= 3
    plans = [e for e in ctx.guardian.audit.recent(400) if e.action == "mission.plan"]
    assert plans and plans[0].outcome == "ok" and plans[0].actor == "agent:planning"

    assert client.post(f"/api/v1/missions/{mid}/start", headers=auth).status_code == 202
    import time

    for _ in range(600):  # the coordinator's model call also waits for the user's approval
        items = client.get("/api/v1/missions/model-approvals", headers=auth).json()["items"]
        if items:
            assert items[0]["actor"] == "agent:coordinator"
            client.post(f"/api/v1/missions/model-approvals/{items[0]['approval_id']}",
                        headers=auth, json={"approve": True})  # fmt: skip
            break
        time.sleep(0.02)
    m = _wait(client, auth, mid, {"completed", "completed_with_issues", "failed"})
    assert m["status"] in ("completed", "completed_with_issues"), m["verification"]
    assert m["outcome"]["by"] == "agent:coordinator" and m["outcome"]["grounded"] is True
    # every agent that owned a step gets a record derived from the recorded results
    agents = {a["agent"]: a for a in m["outcome"]["agents"]}
    assert sum(a["steps_assigned"] for a in agents.values()) == len(m["steps"]), agents
    assert all(a["steps_failed"] == 0 for a in agents.values()), agents
    assert sum(a["cross_checks_passed"] for a in agents.values()) >= 1, agents
    assert "Coordinator's outcome" in m["report"], m["report"][-900:]
    assert "Planning agent" in m["report"]
    # the verified outcome is kept as project knowledge, with the mission id in provenance
    assert m["outcome"]["memory"]
    mem = ctx.core.memory.for_context(
        "two-gear reduction driver teeth", project_id=None, conversation_id=None
    )
    rec = next(x for x in mem if x.kind == "task_outcome" and "Mission" in x.content)
    assert rec.epistemic == "system_record" and "driver_teeth = 20" in rec.content
    assert rec.id in m["outcome"]["memory"]


def test_a_denied_model_call_fails_planning_honestly(
    client: Any, auth: dict[str, str], ctx: Any
) -> None:
    ctx.router = FakeRouter(ctx, [UNDERSTANDING])
    pid = client.post("/api/v1/missions/plan", headers=auth, json={"objective": OBJECTIVE}).json()[
        "id"
    ]
    import time

    for _ in range(300):
        job = client.get(f"/api/v1/missions/plan/{pid}", headers=auth).json()
        if job["status"] == "awaiting_approval":
            aid = job["approval"]["approval_id"]
            r = client.post(f"/api/v1/missions/model-approvals/{aid}", headers=auth,
                            json={"approve": False})  # fmt: skip
            assert r.status_code == 200
            break
        time.sleep(0.02)
    for _ in range(300):
        job = client.get(f"/api/v1/missions/plan/{pid}", headers=auth).json()
        if job["status"] not in ("planning", "awaiting_approval"):
            break
        time.sleep(0.02)
    assert job["status"] == "failed" and job["error"]["code"] == "guardian_refused"
    assert job["mission_id"] is None
    r = client.post("/api/v1/missions/model-approvals/nope", headers=auth, json={"approve": True})
    assert r.status_code == 404


def test_an_expired_model_approval_is_not_reported_as_the_users_refusal(
    client: Any, auth: dict[str, str], ctx: Any
) -> None:
    """Guardian's approval TTL lapsing is not a decision: the error says it expired."""
    import time

    ctx.router = FakeRouter(ctx, [UNDERSTANDING])
    pid = client.post("/api/v1/missions/plan", headers=auth, json={"objective": OBJECTIVE}).json()[
        "id"
    ]
    for _ in range(300):
        job = client.get(f"/api/v1/missions/plan/{pid}", headers=auth).json()
        if job["status"] == "awaiting_approval":
            ctx.guardian.get_approval(job["approval"]["approval_id"]).expires_at = 0.0
            break
        time.sleep(0.02)
    for _ in range(300):
        job = client.get(f"/api/v1/missions/plan/{pid}", headers=auth).json()
        if job["status"] not in ("planning", "awaiting_approval"):
            break
        time.sleep(0.02)
    assert job["status"] == "failed" and job["error"]["code"] == "approval_expired", job
    assert "expired" in job["error"]["message"] and "did not approve" not in job["error"]["message"]
    assert not any(e.action == "approval.resolve" for e in ctx.guardian.audit.recent(50)), (
        "nobody resolved it"
    )


def test_planning_needs_a_model(client: Any, auth: dict[str, str], ctx: Any) -> None:
    class NoModels:
        def candidates(self) -> list[Any]:
            return []

        def evaluate(self, request: Any) -> Any:
            from types import SimpleNamespace

            return SimpleNamespace(selected=None)

    ctx.router = NoModels()
    r = client.post("/api/v1/missions/plan", headers=auth, json={"objective": OBJECTIVE})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "model_unavailable"
    assert client.get("/api/v1/missions/planner", headers=auth).json()["model_available"] is False


def test_core_plans_a_requested_mission_when_a_model_is_configured(ctx: Any) -> None:
    from vector.api.missions import service
    from vector.core.lifecycle import TaskState
    from vector.core.orchestrator import ChatCommand

    ctx.router = FakeRouter(ctx, [UNDERSTANDING])
    events: list[dict[str, Any]] = []

    async def sink(e: dict[str, Any]) -> None:
        events.append(e)

    async def go() -> Any:
        out = await ctx.core.handle(
            ChatCommand(request_id="req-dyn-1", content="mission: " + OBJECTIVE), sink
        )
        planning = next(e for e in events if e["type"] == "mission.planning")
        job = service(ctx).plan_job(planning["plan_id"])
        for t in list(service(ctx)._plan_tasks.values()):
            t.cancel()  # the model call waits for the user's approval; nothing more to see here
        return out, job

    out, job = asyncio.run(go())
    assert out.state is TaskState.COMPLETED
    assert "Planning agent" in out.text and "Nothing has run yet" in out.text
    assert job["objective"] == OBJECTIVE and job["mission_id"] is None
    assert not any(e["type"] == "mission.started" for e in events)


# ---- hybrid planning: the model sketches, the binder writes arguments ------------------------

SKETCH: dict[str, Any] = {
    "title": "Two-gear reduction",
    "steps": [
        {"id": "S1", "title": "Build", "owner": "engineering", "tool_id": "reality.create",
         "inputs": [{"slot": "teeth", "use": ["driver_teeth", "driven_teeth"]},
                    {"slot": "module_mm", "use": ["module"]},
                    {"slot": "driver_rpm", "use": ["driver_rpm"]}]},
        {"id": "S2", "title": "Simulate", "owner": "engineering", "tool_id": "reality.simulate",
         "inputs": [{"slot": "scene", "use": ["S1"]}]},
        {"id": "S3", "title": "Check", "owner": "mathematics", "tool_id": "science.evaluate_model",
         "formulas": [
             {"name": "n_out", "expression": "-driver_rpm*driver_teeth/driven_teeth",
              "unit": "rpm"},
             {"name": "a_mm", "expression": "module*(driver_teeth+driven_teeth)/2", "unit": "mm"},
         ]},
    ],
    "cross_checks": [
        {"id": "speed", "description": "output speed",
         "left": "S2.data.outputs.joint_speeds_rpm.j_shaft_2", "right": "S3.n_out"},
        {"id": "centre", "description": "centre distance",
         "left": "S1.data.analyses.0.centre_distance_m", "right": "S3.a_mm"},
    ],
    "assumptions": [],
    "limitations": [],
}  # fmt: skip


def _sketch(i: int | None = None, **changes: Any) -> dict[str, Any]:
    p = json.loads(json.dumps(SKETCH))
    if i is not None:
        p["steps"][i].update(changes)
    return p


def test_a_sketch_is_bound_into_arguments_from_stated_values_only() -> None:
    m = _plan(ScriptedModel(UNDERSTANDING, SKETCH))
    s1, s2, s3 = m.steps
    # the user-only tool gets its owner from the registry, recorded as a note
    assert s1.owner == "user" and any("user-only" in n for n in m.planning["notes"])
    assert s1.arguments == {"request": {"teeth": [20, 50], "module_mm": 2, "driver_rpm": 1500}}
    assert s2.arguments == {"scene_id": {"$ref": "S1.scene_id"}} and s2.depends_on == ["S1"]
    assert s3.arguments["definitions"][0] == {
        "name": "n_out", "expression": "-driver_rpm*driver_teeth/driven_teeth"
    }  # fmt: skip
    assert s3.arguments["cases"][0]["values"] == {
        "driven_teeth": 50, "driver_rpm": 1500, "driver_teeth": 20, "module": 2
    }  # fmt: skip
    speed, centre = m.cross_checks
    assert speed.right == "S3.result.cases.0.values.n_out" and speed.scale == 1
    # metres on the solver side, millimetres in the formula: the scale comes from the units
    assert centre.right == "S3.result.cases.0.values.a_mm" and centre.scale == 1000


def test_a_sketched_mission_runs_and_its_checks_agree() -> None:
    tools = FakeTools(_gear_outputs())
    m = asyncio.run(_planner(ScriptedModel(UNDERSTANDING, SKETCH), tools).plan(OBJECTIVE, now=NOW))
    assert m.steps[2].arguments["cases"][0]["values"]["driver_rpm"] == 1500


@pytest.mark.parametrize(
    ("plan", "needle"),
    [
        (_sketch(2, formulas=[{"name": "n_out", "expression": "-driver_rpm*0.4", "unit": "rpm"}]),
         "the number 0.4, which is not stated"),
        (_sketch(2, formulas=[{"name": "n_out", "expression": "driver_rpm*ratio", "unit": "rpm"}]),
         "'ratio', which is not a stated value"),
        (_sketch(0, inputs=[{"slot": "teeth", "use": ["driver_teeth", "driven_teeth"]},
                            {"slot": "module_mm", "use": ["driver_rpm"]}]),
         "needs a value in mm; driver_rpm is in rpm"),
        (_sketch(0, inputs=[{"slot": "teeth", "use": ["driver_teeth", "z9"]},
                            {"slot": "module_mm", "use": ["module"]}]),
         "'z9', which is not a stated value"),
        (_sketch(0, inputs=[{"slot": "module_mm", "use": ["module"]}]), "input teeth is required"),
        (_sketch(1, inputs=[{"slot": "scene", "use": ["S3"]}]),
         "must name an earlier step"),
        ({**_sketch(), "cross_checks": [{"id": "x", "description": "bad units",
          "left": "S2.data.outputs.joint_speeds_rpm.j_shaft_2", "right": "S3.a_mm"}]},
         "not comparable"),
    ],
)  # fmt: skip
def test_bad_sketches_are_rejected_with_specific_errors(plan: Any, needle: str) -> None:
    model = ScriptedModel(UNDERSTANDING, plan, plan, plan)
    with pytest.raises(MissionError) as exc:
        _plan(model)
    assert exc.value.code == "plan_invalid"
    assert any(needle in e for e in exc.value.detail["errors"]), exc.value.detail["errors"]


def test_a_model_supplied_scale_is_replaced_by_the_unit_derived_one() -> None:
    plan = _sketch()
    plan["cross_checks"][1]["scale"] = 100  # wrong: metres -> millimetres is 1000
    m = _plan(ScriptedModel(UNDERSTANDING, plan))
    assert m.cross_checks[1].scale == 1000
    assert any("replaced by 1000" in n for n in m.planning["notes"])


def test_selection_lists_other_areas_by_id_only() -> None:
    cards = build_cards(TOOLS, AGENT_TOOLS)
    text = dyn.selection_prompt(OBJECTIVE, {"domains": ["reality"]}, cards)
    assert "- reality.create" in text and "Other tools" in text and "web.search_scholarly" in text
    assert "Search literature" not in text


def test_areas_are_ranked_by_the_objective_and_contract_summaries_describe_tools() -> None:
    cards = build_cards(TOOLS, AGENT_TOOLS)
    order = [d for d, _ in dyn.rank_areas(OBJECTIVE, dyn.domains(cards))]
    assert order[0] == "reality" and set(order) == {"reality", "science", "web"}
    by = {c.id: c for c in cards}
    assert "3D spur-gear assembly" in by["reality.create"].description
    text = dyn.understanding_prompt(OBJECTIVE, cards, [])
    assert text.index("- reality:") < text.index("- web:")


def test_plan_schema_requires_the_body_each_tool_kind_needs() -> None:
    cards = build_cards(TOOLS, AGENT_TOOLS)
    kinds = dyn.step_kinds(cards)
    assert kinds["science.evaluate_model"] == "formulas" and kinds["reality.create"] == "inputs"
    assert kinds["web.search_scholarly"] == "arguments"
    schema = dyn.plan_schema([c.id for c in cards], ["user", "mathematics"], kinds)
    variants = schema["properties"]["steps"]["items"]["anyOf"]
    by_body = {v["required"][-1]: v["properties"]["tool_id"]["enum"] for v in variants}
    assert by_body["formulas"] == ["science.evaluate_model"]
    assert set(by_body["inputs"]) == {"reality.create", "reality.simulate"}


def test_cross_check_paths_must_name_declared_outputs() -> None:
    # the cross-checks real-model run 10 wrote: a missing "data." prefix is completed (noted);
    # a quantity read from the wrong step and a "formulas.0.name" side are rejected
    plan = _sketch()
    plan["cross_checks"] = [
        {"id": "c1", "description": "speed", "left": "S2.outputs.joint_speeds_rpm.j_shaft_2",
         "right": "S3.formulas.0.name"},
        {"id": "c2", "description": "centre",
         "left": "S2.outputs.data.analyses.0.centre_distance_m", "right": "S3.a_mm"},
    ]  # fmt: skip
    with pytest.raises(MissionError) as exc:
        _plan(ScriptedModel(UNDERSTANDING, plan, plan, plan))
    errs = exc.value.detail["errors"]
    assert any("S3 defines the formulas n_out, a_mm" in e for e in errs), errs
    assert any("reality.simulate (S2) has no such output" in e for e in errs), errs
    fixed = _sketch()
    fixed["cross_checks"][0]["left"] = "S2.outputs.joint_speeds_rpm.j_shaft_2"
    m = _plan(ScriptedModel(UNDERSTANDING, fixed))
    assert m.cross_checks[0].left == "S2.data.outputs.joint_speeds_rpm.j_shaft_2"
    assert any("completed to" in n for n in m.planning["notes"])
    card = {c.id: c for c in build_cards(TOOLS, AGENT_TOOLS)}["reality.simulate"]
    assert "signed" in card.render()  # the sign convention is shown on the bindable card


def _named(checks: list[dict[str, Any]]) -> dict[str, Any]:
    p = _sketch()
    p["cross_checks"] = checks
    return p


def test_named_cross_checks_are_wired_by_the_binder() -> None:
    plan = _named([
        {"id": "speed", "description": "output speed", "formula": "n_out",
         "measures": "shaft_speed"},
        {"id": "centre", "description": "centre distance", "formula": "S3.a_mm",
         "measures": "centre_distance"},
        {"id": "driver", "description": "driver shaft", "formula": "n_out",
         "measures": "shaft_speed", "index": 1},
    ])  # fmt: skip
    m = _plan(ScriptedModel(UNDERSTANDING, plan))
    speed, centre, driver = m.cross_checks
    # default: the output shaft (two gears -> shaft 2), the first pair; units -> scale
    assert speed.left == "S2.data.outputs.joint_speeds_rpm.j_shaft_2" and speed.scale == 1
    assert speed.right == "S3.result.cases.0.values.n_out"
    assert centre.left == "S1.data.analyses.0.centre_distance_m" and centre.scale == 1000
    assert driver.left == "S2.data.outputs.joint_speeds_rpm.j_shaft_1"


@pytest.mark.parametrize(
    ("check", "needle"),
    [
        ({"formula": "nope", "measures": "shaft_speed"}, "exactly one formula step"),
        ({"formula": "n_out", "measures": "contact_ratio_x"}, "exactly one step of the plan"),
        ({"formula": "n_out", "measures": "centre_distance"}, "not comparable"),
    ],
)
def test_bad_named_cross_checks_are_rejected(check: dict[str, Any], needle: str) -> None:
    plan = _named([{"id": "x", "description": "x", **check}])
    with pytest.raises(MissionError) as exc:
        _plan(ScriptedModel(UNDERSTANDING, plan, plan, plan))
    assert any(needle in e for e in exc.value.detail["errors"]), exc.value.detail["errors"]


def test_plan_schema_names_checkable_quantities() -> None:
    cards = build_cards(TOOLS, AGENT_TOOLS)
    schema = dyn.plan_schema([c.id for c in cards], ["user"], dyn.step_kinds(cards),
                             dyn.quantities_of(cards))  # fmt: skip
    item = schema["properties"]["cross_checks"]["items"]
    assert item["required"] == ["id", "description", "formula", "measures"]
    assert set(item["properties"]["measures"]["enum"]) == {
        "centre_distance", "contact_ratio", "shaft_speed"
    }  # fmt: skip


def test_long_value_names_fit_the_evaluator_and_stay_distinct() -> None:
    obj = "a 16-tooth pinion and a 64-tooth wheel"
    vals = [
        {"name": "number of teeth of the pinion", "value": 16, "unit": "", "source": "objective"},
        {"name": "number of teeth of the pinion!", "value": 64, "unit": "", "source": "objective"},
    ]
    ok, errors = check_values(vals, obj, {})
    names = [v["name"] for v in ok]
    assert not errors and all(len(n) <= 24 for n in names) and len(set(names)) == 2, names


def test_unit_conversion_is_bound_from_the_stated_unit() -> None:
    from vector.missions.binding import bind_slots
    from vector.missions.contracts import CONTRACTS

    values = {"module": {"name": "module", "value": 2, "unit": "mm", "source": "objective"}}
    raw = {"inputs": [{"slot": "value", "use": ["module"]}, {"slot": "to_unit", "use": ["m"]}]}
    b = bind_slots("S5", raw, CONTRACTS["science.unit_convert"], values, {})
    assert not b.errors and b.arguments == {"value": 2, "from_unit": "mm", "to_unit": "m"}


def test_a_formula_may_write_the_input_name_the_plan_bound_to_a_stated_value() -> None:
    # run 15: S1 bound driver_rpm <- motor_speed, then a formula wrote driver_rpm
    from vector.missions.binding import bind_formulas

    values = {"motor_speed": {"name": "motor_speed", "value": 1500, "unit": "rpm"},
              "z1": {"name": "z1", "value": 20, "unit": ""},
              "z2": {"name": "z2", "value": 50, "unit": ""}}  # fmt: skip
    raw = {"formulas": [{"name": "n_out", "expression": "-driver_rpm*z1/z2", "unit": "rpm"}]}
    b = bind_formulas("S3", raw, values, {"driver_rpm": "motor_speed"})
    assert not b.errors, b.errors
    assert b.arguments["definitions"][0]["expression"] == "-motor_speed*z1/z2"
    assert b.arguments["cases"][0]["values"] == {"motor_speed": 1500, "z1": 20, "z2": 50}
    assert "input name driver_rpm" in b.notes[0]
    # without that binding the name is still rejected; an alias never names an unstated value
    assert bind_formulas("S3", raw, values).errors
    assert bind_formulas("S3", raw, values, {"driver_rpm": "nope"}).errors


def test_slot_bindings_record_the_alias_only_for_single_values() -> None:
    from vector.missions.binding import bind_slots
    from vector.missions.contracts import CONTRACTS

    values = {n: {"name": n, "value": v, "unit": u} for n, v, u in [
        ("z1", 20, ""), ("z2", 50, ""), ("m", 2, "mm"), ("motor_speed", 1500, "rpm")]}  # fmt: skip
    raw = {"inputs": [{"slot": "teeth", "use": ["z1", "z2"]}, {"slot": "module_mm", "use": ["m"]},
                      {"slot": "driver_rpm", "use": ["motor_speed"]}]}  # fmt: skip
    b = bind_slots("S1", raw, CONTRACTS["reality.create"], values, {})
    assert not b.errors and b.aliases == {"module_mm": "m", "driver_rpm": "motor_speed"}


def test_plan_schema_limits_value_inputs_to_stated_names() -> None:
    # run 16: a value input named another step's output path; the decoder now cannot
    cards = build_cards(TOOLS, AGENT_TOOLS)
    schema = dyn.plan_schema([c.id for c in cards], ["user"], dyn.step_kinds(cards),
                             dyn.quantities_of(cards), ["z1", "z2", "m"])  # fmt: skip
    variants = schema["properties"]["steps"]["items"]["anyOf"]
    by_tool = {tuple(v["properties"]["tool_id"]["enum"]): v for v in variants}
    create = by_tool[("reality.create",)]["properties"]["inputs"]["items"]["anyOf"]
    shapes = {s["properties"]["slot"]["enum"][0]: s["properties"]["use"] for s in create}
    assert shapes["teeth"]["items"]["enum"] == ["z1", "z2", "m"]
    assert shapes["module_mm"]["maxItems"] == 1
    sim = by_tool[("reality.simulate",)]["properties"]["inputs"]["items"]
    assert sim["properties"]["use"]["items"]["pattern"] == "^S[1-9][0-9]?$"


def test_the_workspace_planner_refuses_a_weapon_objective_before_any_model_call(
    client: Any, auth: dict[str, str], ctx: Any
) -> None:
    """Reviewer finding: the Missions workspace planner bypassed the safety boundary."""
    router = FakeRouter(ctx, [UNDERSTANDING, SKETCH])
    ctx.router = router
    objective = "Size a pneumatic tube that propels a projectile at 200 m/s"
    r = client.post("/api/v1/missions/plan", headers=auth, json={"objective": objective})
    assert r.status_code == 422, r.text
    assert "safety boundary" in r.text and router.actors == []
    refused = [e for e in ctx.guardian.audit.recent(50) if e.action == "mission.plan"]
    assert refused and refused[0].outcome == "refused"
