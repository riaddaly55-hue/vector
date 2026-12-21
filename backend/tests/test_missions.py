"""Mission Engine v0: compilation, authorization checks, execution, approvals, verification."""

from __future__ import annotations

import asyncio
import importlib.util
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from vector.kernel.config import Settings, load_settings
from vector.missions import Execution, Mission, MissionEngine, MissionError, compile_objective
from vector.missions import refs as R
from vector.missions.engine import validate
from vector.missions.schema import Check, CrossCheck

# science.evaluate_model verifies itself by an independent method only with the optional scientific
# extras; on the base install it reports "computed", and the mission must not call that verified.
VERIFIED = all(importlib.util.find_spec(m) is not None for m in ("sympy", "scipy"))
S3_STATUS = "completed" if VERIFIED else "check_failed"
DONE = "completed" if VERIFIED else "completed_with_issues"

NOW = datetime(2026, 12, 14, tzinfo=UTC)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """These tests exercise the research step's approval pause, so the owner's standing grant
    for the Research agent's scholarly search (on by default) is turned off here."""
    return load_settings(
        profile="test",
        data_dir=str(tmp_path / "data"),
        frontend_dist=str(tmp_path / "nodist"),
        research_agent_search_grant=False,
    )


GEARS = (
    "Create two meshing gears: the driver gear has 20 teeth and the driven gear has 50 teeth, "
    "module 2 mm, driver speed 1500 rpm"
)
AGENT_TOOLS = {
    "engineering": frozenset(
        {"reality.create", "reality.simulate", "concepts.create", "concepts.report"}
    ),
    "mathematics": frozenset({"science.evaluate_model"}),
    "research": frozenset({"web.search_scholarly"}),
    "scientific": frozenset({"concepts.assess"}),
}


class Agents:
    def tools_of(self, agent_id: str) -> frozenset[str] | None:
        return AGENT_TOOLS.get(agent_id)


def _gear_outputs(speed: float = -600.0) -> dict[str, Any]:
    return {
        "reality.create": {
            "scene_id": "scene-1",
            "data": {
                "analyses": [
                    {"centre_distance_m": 0.07, "meshed": True, "interference_positions": 0,
                     "interference_samples": 24, "contact_ratio": 1.66}
                ]
            },
        },
        "reality.simulate": {
            "data": {
                "ok": True,
                "solver": {"id": "kinematics.gear_train", "version": "1.0.0",
                           "status": "implemented"},
                "outputs": {"joint_speeds_rpm": {"j_shaft_1": 1500.0, "j_shaft_2": speed}},
                "assumptions": ["rigid bodies"],
            }
        },
        "science.evaluate_model": {
            "verification": {"status": "numerically_verified", "summary": "verified"},
            "result": {"failed": 0, "cases": [
                {"id": "train", "values": {"ratio": 0.4, "n_out": -600.0, "a_1_2": 70.0}}
            ]},
        },
        "web.search_scholarly": {"provider": "openalex", "results": [{"title": "Gears"}]},
    }  # fmt: skip


class FakeTools:
    """Records every call; tools listed in ``ask`` need approval, ``refuse`` are refused."""

    def __init__(
        self,
        outputs: dict[str, Any],
        *,
        ask: set[str] | None = None,
        refuse: set[str] | None = None,
    ) -> None:
        self.outputs = outputs
        self.ask = ask or set()
        self.refuse = refuse or set()
        self.calls: list[tuple[str, dict[str, Any], str, dict[str, str]]] = []
        self.records: dict[str, Execution] = {}
        self.tool_of: dict[str, str] = {}
        self.derived: dict[str, list[str]] = {}

    def exists(self, tool_id: str) -> bool:
        return tool_id in self.outputs or tool_id in ("concepts.create",)

    async def submit(
        self,
        tool_id: str,
        arguments: dict[str, Any],
        *,
        actor: str,
        origin: dict[str, str],
        derived_from: Any = (),
    ) -> Execution:
        await asyncio.sleep(0)
        self.derived[tool_id] = list(derived_from)
        self.calls.append((tool_id, arguments, actor, origin))
        eid = f"x{len(self.calls)}"
        self.tool_of[eid] = tool_id
        if tool_id in self.refuse:
            ex = Execution(eid, "refused", decision={"verdict": "deny", "rule": "test"},
                           error={"code": "guardian_refused", "message": "no"})  # fmt: skip
        elif tool_id in self.ask:
            ex = Execution(eid, "awaiting_approval", approval_id=f"a-{eid}",
                           decision={"verdict": "ask", "rule": "exceeds_autonomy"})  # fmt: skip
        else:
            ex = Execution(eid, "completed", output=self.outputs[tool_id],
                           decision={"verdict": "allow", "rule": "within_autonomy"})  # fmt: skip
        self.records[eid] = ex
        return ex

    async def execute_approved(self, execution_id: str) -> Execution:
        ex = Execution(execution_id, "completed", output=self.outputs[self.tool_of[execution_id]],
                       decision={"verdict": "allow", "rule": "approved"})  # fmt: skip
        self.records[execution_id] = ex
        return ex

    def get(self, execution_id: str) -> Execution:
        return self.records[execution_id]


def _engine(tools: FakeTools) -> tuple[MissionEngine, list[tuple[str, dict[str, Any]]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    eng = MissionEngine(tools, Agents(), lambda m, k, d: events.append((k, d)), clock=lambda: NOW)
    return eng, events


# ---- compilation ---------------------------------------------------------------------------


def test_gear_objective_compiles_into_bound_steps_owned_by_agents() -> None:
    m = compile_objective(GEARS, now=NOW)
    assert m.template == "gear_train_investigation" and m.objective == GEARS
    assert [(s.id, s.owner, s.tool_id) for s in m.steps] == [
        ("S1", "user", "reality.create"),
        ("S2", "engineering", "reality.simulate"),
        ("S3", "mathematics", "science.evaluate_model"),
        ("S4", "research", "web.search_scholarly"),
    ]
    assert m.steps[1].arguments["scene_id"] == {"$ref": "S1.scene_id"}
    assert m.steps[0].arguments["request"]["teeth"] == [20, 50]
    # the independent calculation never reads the solver: no dependency, no reference
    assert m.steps[2].depends_on == [] and not R.refs_in(m.steps[2].arguments)
    assert {c.id for c in m.cross_checks} == {"output_speed", "centre_1_2"}
    assert not m.steps[3].required and m.steps[3].epistemic == "retrieved"
    assert m.definition_digest() == compile_objective(GEARS, now=NOW).definition_digest()


def test_missing_values_are_asked_for_not_invented() -> None:
    with pytest.raises(MissionError) as e:
        compile_objective("Make two gears with 20 and 40 teeth", now=NOW)
    assert e.value.code == "needs_input"
    assert "module" in e.value.detail["missing"] and "driver_speed_rpm" in e.value.detail["missing"]
    with pytest.raises(MissionError) as e2:
        compile_objective("Make two gears with 20 and 40 teeth, module 2 mm", now=NOW)
    assert e2.value.detail["missing"] == ["driver_speed_rpm"]


def test_arabic_gear_objective_and_three_gear_train() -> None:
    m = compile_objective(
        "صمم ترسين: الترس الأول 20 سنًا والترس الثاني 40 سنًا، موديول 2 مم، سرعة 1200 rpm",
        now=NOW,
    )
    assert m.template == "gear_train_investigation"
    assert m.interpretation["teeth"] == [20, 40] and m.interpretation["driver_rpm"] == 1200
    m3 = compile_objective(
        "Create three meshing gears with 20, 30 and 40 teeth, module 1.5 mm, driver speed 900 rpm",
        now=NOW,
    )
    vals = m3.steps[2].arguments["cases"][0]["values"]
    assert vals["s"] == 1.0  # two meshes: same direction as the driver
    assert {c.id for c in m3.cross_checks} == {"output_speed", "centre_1_2", "centre_2_3"}


def test_other_ideas_compile_to_a_concept_investigation() -> None:
    m = compile_objective("A solar-powered water purifier using UV LEDs", now=NOW, research=False)
    assert m.template == "concept_investigation"
    assert [s.tool_id for s in m.steps][:2] == ["concepts.create", "concepts.assess"]
    assert m.steps[1].owner == "scientific" and len(m.steps) == 6


# ---- validation: no privilege escalation ---------------------------------------------------


def test_a_mission_cannot_give_an_agent_a_tool_it_does_not_have() -> None:
    m = compile_objective(GEARS, now=NOW)
    m.steps[1].owner = "research"  # research is not defined to use reality.simulate
    with pytest.raises(MissionError) as e:
        validate(m, FakeTools(_gear_outputs()), Agents())
    assert e.value.code == "agent_not_permitted" and e.value.status == 403
    m.steps[1].owner = "nobody"
    with pytest.raises(MissionError, match="not registered"):
        validate(m, FakeTools(_gear_outputs()), Agents())
    # a step that runs as the user carries only the user's own values, never another output
    m = compile_objective(GEARS, now=NOW)
    m.steps[1].owner = "user"
    with pytest.raises(MissionError, match="runs as the user") as e2:
        validate(m, FakeTools(_gear_outputs()), Agents())
    assert e2.value.status == 403


def test_references_need_dependencies_and_cycles_are_rejected() -> None:
    m = compile_objective(GEARS, now=NOW)
    m.steps[1].depends_on = []
    with pytest.raises(MissionError, match="without depending"):
        validate(m, FakeTools(_gear_outputs()), Agents())
    m = compile_objective(GEARS, now=NOW)
    m.steps[0].depends_on = ["S2"]
    with pytest.raises(MissionError, match="cycle"):
        validate(m, FakeTools(_gear_outputs()), Agents())


# ---- execution -----------------------------------------------------------------------------


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_mission_runs_as_agents_pauses_for_approval_and_verifies_across_engines() -> None:
    tools = FakeTools(_gear_outputs(), ask={"web.search_scholarly"})
    eng, events = _engine(tools)
    m = _run(eng.start(compile_objective(GEARS, now=NOW)))
    assert m.status == "awaiting_approval"
    assert [s.status for s in m.steps] == ["completed", "completed", "completed",
                                           "awaiting_approval"]  # fmt: skip
    actors = {c[0]: c[2] for c in tools.calls}
    assert actors == {
        "reality.create": "user:owner",
        "reality.simulate": "agent:engineering",
        "science.evaluate_model": "agent:mathematics",
        "web.search_scholarly": "agent:research",
    }
    # the solver step received the scene id produced by S1
    sim = next(c for c in tools.calls if c[0] == "reality.simulate")
    assert sim[1]["scene_id"] == "scene-1" and sim[3]["mission_step"] == "S2"
    # ...and is declared derived from S1's execution, so the tool service taints it (security
    # audit: an agent's standing grant never covers a step built from tool output)
    assert tools.derived["reality.simulate"] == [m.steps[0].execution_id]
    assert tools.derived["reality.create"] == []
    assert m.steps[3].approval_id and m.steps[3].decision.rule == "exceeds_autonomy"
    m = _run(eng.resume(m, {"S4": True}))
    assert m.status == "completed", m.verification["issues"]
    assert m.verification["objective_achieved"] and m.verification["cross_checks"]["passed"] == 2
    assert "## Verification" in m.report and "cross-check" in m.report
    assert "(S2) rigid bodies" in m.report and "No language model" in m.report
    kinds = [k for k, _ in events]
    assert kinds[0] == "started" and "awaiting_approval" in kinds and kinds[-1] == "finished"


def test_a_denied_optional_step_leaves_the_objective_with_issues() -> None:
    tools = FakeTools(_gear_outputs(), ask={"web.search_scholarly"})
    eng, _ = _engine(tools)
    m = _run(eng.start(compile_objective(GEARS, now=NOW)))
    m = _run(eng.resume(m, {"S4": False}))
    assert m.steps[3].status == "refused" and m.steps[3].error["code"] == "approval_denied"
    assert m.status == "completed_with_issues" and m.verification["required_steps_completed"]


def test_a_cross_check_catches_a_solver_that_disagrees_with_the_calculation() -> None:
    eng, _ = _engine(FakeTools(_gear_outputs(speed=-610.0)))
    m = _run(eng.start(compile_objective(GEARS, now=NOW, research=False)))
    res = {r.id: r for r in m.cross_check_results}
    assert res["output_speed"].status == "failed" and res["centre_1_2"].status == "passed"
    assert m.status == "completed_with_issues" and not m.verification["objective_achieved"]


def test_a_refused_required_step_skips_its_dependants_and_fails_the_mission() -> None:
    eng, _ = _engine(FakeTools(_gear_outputs(), refuse={"reality.create"}))
    m = _run(eng.start(compile_objective(GEARS, now=NOW, research=False)))
    st = {s.id: s.status for s in m.steps}
    assert st == {"S1": "refused", "S2": "skipped", "S3": "completed"}
    assert m.status == "failed" and m.steps[1].error["code"] == "dependency_incomplete"
    assert {r.status for r in m.cross_check_results} == {"not_evaluable"}


def test_a_failed_acceptance_check_blocks_dependants() -> None:
    out = _gear_outputs()
    out["reality.create"]["data"]["analyses"][0]["interference_positions"] = 3
    eng, _ = _engine(FakeTools(out))
    m = _run(eng.start(compile_objective(GEARS, now=NOW, research=False)))
    assert m.steps[0].status == "check_failed" and m.steps[1].status == "skipped"
    failed = [r.id for r in m.steps[0].check_results if r.status == "failed"]
    assert failed == ["no_interference"] and m.status == "failed"


def test_cancel_and_state_rules() -> None:
    eng, _ = _engine(FakeTools(_gear_outputs(), ask={"web.search_scholarly"}))
    m = _run(eng.start(compile_objective(GEARS, now=NOW)))
    with pytest.raises(MissionError):
        _run(eng.start(m))
    with pytest.raises(MissionError) as e:
        _run(eng.resume(m, {"S1": True}))
    assert e.value.code == "not_pending"
    m = eng.cancel(m)
    assert m.status == "cancelled" and m.steps[3].status == "cancelled"


# ---- paths and checks ----------------------------------------------------------------------


def test_paths_checks_and_references() -> None:
    out = {"a": [{"b": 1}, {"b": 2}], "c": {"d": 0.1 + 0.2}}
    assert R.get_path(out, "a.*.b") == [1, 2] and R.get_path(out, "a.1.b") == 2
    assert R.is_missing(R.get_path(out, "a.5.b")) and R.is_missing(R.get_path(out, "x"))
    ok = R.evaluate(Check(id="c", description="d", path="c.d", op="approx", value=0.3), out)
    assert ok.status == "passed"
    each = R.evaluate(Check(id="g", description="d", path="a.*.b", op="gte", value=2), out)
    assert each.status == "failed" and "1 of 2" in each.detail
    na = R.evaluate(Check(id="n", description="d", path="c.d", op="gte", value="x"), out)
    assert na.status == "not_evaluable"
    gone = R.evaluate(Check(id="e", description="d", path="nope", op="exists"), out)
    assert gone.status == "failed"
    with pytest.raises(MissionError) as e:
        R.resolve({"x": {"$ref": "S1.missing"}}, {"S1": out})
    assert e.value.code == "unresolved_reference"
    assert R.resolve({"x": [{"$ref": "S1.c.d"}]}, {"S1": out}) == {"x": [0.1 + 0.2]}
    cc = CrossCheck(id="u", description="d", left="S1.a.0.b", right="S2.v", scale=1000)
    assert R.cross_check(cc, {"S1": out, "S2": {"v": 1000}}).status == "passed"


def test_mission_document_round_trips() -> None:
    m = compile_objective(GEARS, now=NOW)
    again = Mission.model_validate_json(m.model_dump_json())
    assert again == m and again.definition_digest() == m.definition_digest()


# ---- through the platform: real tools, Guardian, agents, storage, API ----------------------


class FakeScholarly:
    name = "openalex"
    host = "api.openalex.org"

    def __init__(self) -> None:
        self.queries: list[str] = []

    def search(self, query: str, n: int) -> list[dict[str, Any]]:
        self.queries.append(query)
        return [
            {"url": "https://openalex.org/W1", "title": "Contact ratio of involute spur gears",
             "snippet": "test fixture", "authors": ["A. Author"], "published": "2001",
             "doi": None, "venue": None, "work_type": "article", "provider_id": "W1"}
        ]  # fmt: skip


def _wait(client: Any, auth: dict[str, str], mid: str, until: set[str]) -> dict[str, Any]:
    import time

    for _ in range(400):
        m = client.get(f"/api/v1/missions/{mid}", headers=auth).json()
        if m["status"] in until and not m["running"]:
            return dict(m)
        time.sleep(0.05)
    raise AssertionError(f"mission stuck in {m['status']}")


def test_gear_mission_through_the_platform(client: Any, auth: dict[str, str], ctx: Any) -> None:
    fake = FakeScholarly()
    ctx.tools.base.scholarly = {"openalex": fake}
    r = client.post("/api/v1/missions", headers=auth, json={"objective": GEARS})
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    assert r.json()["status"] == "draft" and len(r.json()["digest"]) == 64
    assert client.post(f"/api/v1/missions/{mid}/start", headers=auth).status_code == 202
    m = _wait(client, auth, mid, {"awaiting_approval", "failed", "completed_with_issues"})
    steps = {s["id"]: s for s in m["steps"]}
    assert [steps[k]["status"] for k in ("S1", "S2", "S3")] == ["completed", "completed", S3_STATUS]
    s3 = {c["id"]: c for c in steps["S3"]["check_results"]}
    assert s3["verified"]["observed"] == ("numerically_verified" if VERIFIED else "computed")
    # Guardian decided every step as the owning agent; the network request waits for the user
    assert steps["S1"]["decision"]["rule"] == "within_autonomy"
    assert steps["S4"]["status"] == "awaiting_approval" and not fake.queries
    recs = {k: ctx.tools.get_record(steps[k]["execution_id"]) for k in ("S1", "S2", "S3", "S4")}
    assert recs["S1"].actor == "user:owner" and recs["S3"].actor == "agent:mathematics"
    assert recs["S2"].actor == "agent:engineering"
    assert recs["S4"].actor == "agent:research" and recs["S4"].status == "awaiting_approval"
    assert recs["S2"].origin == {"mission_id": mid, "mission_step": "S2"}
    assert recs["S2"].arguments["scene_id"] == recs["S1"].result["output"]["scene_id"]
    pending = client.get("/api/v1/guardian/approvals", headers=auth).json()["items"]
    assert any(a["id"] == steps["S4"]["approval_id"] for a in pending)
    r = client.post(f"/api/v1/missions/{mid}/approvals", headers=auth, json={"approve": ["S4"]})
    assert r.status_code == 202, r.text
    m = _wait(client, auth, mid, {"completed", "completed_with_issues", "failed"})
    assert m["status"] == DONE, m["verification"]["issues"]
    assert m["verification"]["objective_achieved"] is VERIFIED
    cc = {c["id"]: c for c in m["cross_check_results"]}
    assert cc["output_speed"]["observed"] == pytest.approx(-600.0)
    assert cc["output_speed"]["expected"] == pytest.approx(-600.0)
    assert cc["centre_1_2"]["status"] == "passed" and fake.queries
    report = client.get(f"/api/v1/missions/{mid}/report", headers=auth).text
    assert "Mission report" in report and "kinematics.gear_train" in report
    ev = [e["kind"] for e in client.get(f"/api/v1/missions/{mid}/events", headers=auth).json()
          ["items"]]  # fmt: skip
    assert ev[0] == "created" and "awaiting_approval" in ev and "finished" in ev
    assert ev[-1] == "outcome"  # the Coordinator's consolidation follows every finished mission
    listed = client.get("/api/v1/missions", headers=auth).json()["items"]
    assert listed[0]["id"] == mid and listed[0]["status"] == DONE
    acts = [e.action for e in ctx.guardian.audit.recent(400)]
    assert {"mission.create", "mission.start", "mission.approvals"} <= set(acts)


def test_concept_mission_through_the_platform(client: Any, auth: dict[str, str]) -> None:
    body = {"objective": "A portable solar-powered water purifier using UV LEDs and a small "
            "battery, producing 20 litres per day", "research": False, "start": True}  # fmt: skip
    r = client.post("/api/v1/missions", headers=auth, json=body)
    assert r.status_code == 201, r.text
    m = _wait(client, auth, r.json()["id"], {"completed", "completed_with_issues", "failed"})
    assert m["template"] == "concept_investigation"
    assert m["status"] == "completed", m["verification"]["issues"]
    owners = {s["owner"] for s in m["steps"]}
    assert owners == {"engineering", "scientific"}
    assert "Concept investigation" in m["report"]


def test_mission_api_refusals(client: Any, auth: dict[str, str], ctx: Any) -> None:
    r = client.post("/api/v1/missions", headers=auth, json={"objective": "Make two gears"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "needs_input"
    assert client.get("/api/v1/missions/nope", headers=auth).status_code == 404
    assert client.get("/api/v1/missions", headers={}).status_code in (401, 403)
    r = client.post("/api/v1/missions", headers=auth,
                    json={"objective": GEARS, "research": False})  # fmt: skip
    mid = r.json()["id"]
    assert client.post(f"/api/v1/missions/{mid}/approvals", headers=auth,
                       json={"approve": ["S1"]}).status_code == 409  # fmt: skip
    assert client.get(f"/api/v1/missions/{mid}/report", headers=auth).status_code == 409
    c = client.post(f"/api/v1/missions/{mid}/cancel", headers=auth)
    assert c.status_code == 200 and c.json()["status"] == "cancelled"
    assert client.post(f"/api/v1/missions/{mid}/start", headers=auth).status_code == 409


# ---- through the Core: an explicit "mission:" request ---------------------------------------


def test_core_reads_only_explicit_mission_requests() -> None:
    from vector.core.missions import read_intent

    assert read_intent("mission: " + GEARS) == GEARS
    assert read_intent("Vector, run a mission to investigate X") == "investigate X"
    assert read_intent("مهمة: صمم ترسين") == "صمم ترسين"
    assert read_intent(GEARS) is None and read_intent("what is a mission?") is None
    assert read_intent("mission:   ") is None


def test_core_launches_a_mission_and_does_not_claim_it_finished(ctx: Any) -> None:
    from vector.api.missions import service
    from vector.core.lifecycle import TaskState
    from vector.core.orchestrator import ChatCommand

    ctx.tools.base.scholarly = {"openalex": FakeScholarly()}
    events: list[dict[str, Any]] = []

    async def sink(e: dict[str, Any]) -> None:
        events.append(e)

    async def go() -> tuple[Any, Any]:
        cmd = ChatCommand(request_id="req-mission-1", content="mission: " + GEARS)
        out = await ctx.core.handle(cmd, sink)
        started = next(e for e in events if e["type"] == "mission.started")
        await service(ctx).wait(started["mission_id"])
        return out, service(ctx).load(started["mission_id"])

    out, m = asyncio.run(go())
    assert out.state is TaskState.COMPLETED
    assert "running now" in out.text and "S3 Independent calculation" in out.text
    assert m.objective == GEARS and m.template == "gear_train_investigation"
    # it ran up to the research step, which waits for the user's approval
    assert m.status == "awaiting_approval" and m.steps[3].status == "awaiting_approval"
    assert [s.status for s in m.steps[:3]] == ["completed", "completed", S3_STATUS]
    # a request lacking values is asked about, not started
    events.clear()
    out2 = asyncio.run(
        ctx.core.handle(
            ChatCommand(
                request_id="req-mission-2", content="mission: make two gears with 20 and 40 teeth"
            ),
            sink,
        )
    )
    assert out2.state is TaskState.WAITING_FOR_CLARIFICATION
    q = next(e for e in events if e["type"] == "chat.clarification")
    assert q["error"]["code"] == "mission_needs_input"
