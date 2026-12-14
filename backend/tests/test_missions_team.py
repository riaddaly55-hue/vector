"""Multi-agent collaboration in the Mission Engine: handoffs, verification gates, failure and
refusal propagation with root causes, parallel and sequential scheduling, per-agent records.

Engine-level tests use deterministic tool fixtures (fault injection); the platform test runs the
real Reality Engine and the real scientific tools."""

from __future__ import annotations

import asyncio
import math
from typing import Any

import pytest

from tests.test_missions import NOW, VERIFIED, FakeTools, _wait
from vector.agents import mission_agent_work
from vector.missions import MissionEngine, MissionError, compile_objective
from vector.missions.engine import validate
from vector.missions.schema import CrossCheck

TEAM = "gear_train_team"
# The mathematics step's acceptance check asks for an independent verification (sympy/scipy, the
# optional scientific extras). Without them it ends check_failed and, by the engine's rule, the
# work that depends on it is skipped; CI runs these tests in the scientific-extras job.
EXTRAS = pytest.mark.skipif(not VERIFIED, reason="needs the optional scientific extras")
GEARS = (
    "Create two meshing gears: the driver gear has 20 teeth and the driven gear has 50 teeth, "
    "module 2 mm, driver speed 1500 rpm"
)
AGENT_TOOLS = {
    "engineering": frozenset({"reality.simulate"}),
    "mathematics": frozenset({"science.evaluate_model"}),
    "data_analysis": frozenset({"science.statistics"}),
    "research": frozenset({"web.search_scholarly"}),
    "verification": frozenset(),
}
W_OUT = -600.0 * 2 * math.pi / 60  # rad/s of the driven shaft


class Agents:
    def tools_of(self, agent_id: str) -> frozenset[str] | None:
        return AGENT_TOOLS.get(agent_id)


def _outputs(*, centre_m: float = 0.07, slope: float = W_OUT, times: Any = None) -> dict[str, Any]:
    t = times if times is not None else [2.0 * k / 20 for k in range(21)]
    return {
        "reality.create": {"scene_id": "scene-1", "data": {"analyses": [
            {"centre_distance_m": centre_m, "meshed": True, "interference_positions": 0,
             "contact_ratio": 1.66}]}},
        "reality.simulate": {"data": {
            "ok": True, "solver": {"status": "implemented"},
            "outputs": {"times_s": t,
                        "joint_angles_rad": {"j_shaft_1": [0.0] * 21,
                                             "j_shaft_2": [W_OUT * x for x in [2.0 * k / 20
                                                                               for k in range(21)]]},
                        "joint_speeds_rpm": {"j_shaft_1": 1500.0, "j_shaft_2": -600.0}}}},
        "science.evaluate_model": {
            "verification": {"status": "numerically_verified"},
            "result": {"failed": 0, "cases": [
                {"id": "train", "values": {"ratio": 0.4, "n_out": -600.0, "a_1_2": 70.0}}]}},
        "science.statistics": {"result": {"descriptive": {
            "slope": slope, "intercept": 0.0, "r_squared": 1.0, "n": 21}}},
        "web.search_scholarly": {"provider": "openalex", "results": [{"title": "Gears"}]},
    }  # fmt: skip


def _run(tools: FakeTools, research: bool = True) -> tuple[Any, list[tuple[str, Any]]]:
    events: list[tuple[str, Any]] = []
    eng = MissionEngine(tools, Agents(), lambda m, k, d: events.append((k, d)), clock=lambda: NOW)
    m = compile_objective(GEARS, now=NOW, template=TEAM, research=research)
    return asyncio.run(eng.start(m)), events


def test_the_team_template_gives_distinct_agents_distinct_work() -> None:
    m = compile_objective(GEARS, now=NOW, template=TEAM)
    owners = {s.id: s.owner for s in m.steps}
    assert owners == {"S1": "user", "S3": "mathematics", "S2": "engineering",
                      "S4": "data_analysis", "S5": "research"}  # fmt: skip
    s = {x.id: x for x in m.steps}
    assert s["S2"].gates == ["centre_1_2"] and s["S2"].depends_on == ["S1", "S3"]
    assert s["S5"].gates == ["output_speed", "trajectory_speed"]
    # the data analysis agent consumes the engineering agent's output, never its own numbers
    assert s["S4"].arguments["x"] == {"$ref": "S2.data.outputs.times_s"}
    assert s["S4"].arguments["y"] == {"$ref": "S2.data.outputs.joint_angles_rad.j_shaft_2"}
    assert {c.owner for c in m.cross_checks} == {"verification"}
    validate(m, FakeTools(_outputs()), Agents())


def test_independent_steps_run_in_parallel_and_values_are_handed_off_validated() -> None:
    tools = FakeTools(_outputs())
    m, events = _run(tools)
    assert m.status == "completed", m.verification["issues"]
    # S1 and S3 have no dependencies: submitted in the same scheduling round, before S2
    order = [c[0] for c in tools.calls]
    assert set(order[:2]) == {"reality.create", "science.evaluate_model"}
    assert order[2:] == ["reality.simulate", "science.statistics", "web.search_scholarly"]
    hand = [(h.from_step, h.to_step, h.ref.split(".", 1)[1], h.status, h.size)
            for h in m.handoffs]  # fmt: skip
    assert hand == [
        ("S1", "S2", "scene_id", "valid", 7),
        ("S2", "S4", "data.outputs.times_s", "valid", 21),
        ("S2", "S4", "data.outputs.joint_angles_rad.j_shaft_2", "valid", 21),
    ]
    assert m.handoffs[1].from_agent == "engineering" and m.handoffs[1].to_agent == "data_analysis"
    gates = {g.id: g for g in m.gate_results}
    assert gates["centre_1_2"].status == "passed" and gates["centre_1_2"].blocks == ["S2"]
    assert gates["trajectory_speed"].blocks == ["S5"] and gates["output_speed"].status == "passed"
    cc = {c.id: c for c in m.cross_check_results}
    assert cc["trajectory_speed"].observed == pytest.approx(-600.0)
    assert ("gate", {"gate": "centre_1_2", "status": "passed", "step": "S2"}) in events
    work = {w.agent: w for w in mission_agent_work(m).agents}
    assert work["engineering"].handoffs_sent == 2 and work["data_analysis"].handoffs_received == 2
    assert work["verification"].gates_passed == 3 and work["verification"].steps_assigned == 0


def test_a_failed_gate_stops_the_work_that_depends_on_it_and_names_the_cause() -> None:
    tools = FakeTools(_outputs(centre_m=0.075))  # the model disagrees with m(z1+z2)/2
    m, _ = _run(tools)
    s = {x.id: x for x in m.steps}
    assert s["S2"].status == "skipped" and s["S2"].error["code"] == "verification_gate_failed"
    assert "reality.simulate" not in [c[0] for c in tools.calls]  # never ran
    assert s["S4"].error["root_cause"] == {"gate": "centre_1_2", "agent": "verification",
                                           "status": "failed"}  # fmt: skip
    assert s["S5"].error["root_cause"]["gate"] == "centre_1_2"
    assert m.status == "failed" and not m.verification["objective_achieved"]


def test_an_inconsistent_specialist_result_is_detected_and_blocks_gated_work() -> None:
    # controlled fault: the trajectory estimate reports the right magnitude, wrong direction
    tools = FakeTools(_outputs(slope=-W_OUT))
    m, _ = _run(tools)
    s = {x.id: x for x in m.steps}
    assert s["S4"].status == "completed"  # the step itself ran and passed its own checks
    gate = {g.id: g for g in m.gate_results}["trajectory_speed"]
    assert gate.status == "failed" and gate.observed == pytest.approx(600.0)
    assert s["S5"].status == "skipped" and "web.search_scholarly" not in [c[0] for c in tools.calls]
    assert m.status == "completed_with_issues"
    assert "cross-check trajectory_speed: failed" in m.verification["issues"]


def test_an_invalid_handoff_fails_the_consumer_before_its_tool_is_called() -> None:
    bad_t = [2.0 * k / 20 for k in range(21)]
    bad_t[7] = math.nan
    tools = FakeTools(_outputs(times=bad_t))
    m, _ = _run(tools, research=False)
    s4 = next(x for x in m.steps if x.id == "S4")
    assert s4.status == "failed" and s4.error["code"] == "handoff_invalid"
    assert "non-finite numbers at [7]" in s4.error["message"]
    assert "science.statistics" not in [c[0] for c in tools.calls]
    bad = [h for h in m.handoffs if h.status == "invalid"]
    assert len(bad) == 1 and bad[0].to_agent == "data_analysis"
    assert mission_agent_work(m).agents[-1].agent in {"data_analysis", "verification"}


def test_a_refusal_propagates_with_its_root_cause() -> None:
    tools = FakeTools(_outputs(), refuse={"reality.simulate"})
    m, _ = _run(tools)
    s = {x.id: x for x in m.steps}
    assert s["S2"].status == "refused"
    for sid in ("S4", "S5"):
        assert s[sid].status == "skipped"
        assert s[sid].error["root_cause"] == {
            "step": "S2",
            "agent": "engineering",
            "status": "refused",
            "code": "guardian_refused",
        }
    assert m.status == "failed"


def test_gates_are_validated_before_a_mission_runs() -> None:
    m = compile_objective(GEARS, now=NOW, template=TEAM)
    s1 = next(x for x in m.steps if x.id == "S1")
    s1.gates = ["output_speed"]  # S1 does not depend on the steps that gate compares
    with pytest.raises(MissionError, match="must all be steps it depends on"):
        validate(m, FakeTools(_outputs()), Agents())
    s1.gates = ["nope"]
    with pytest.raises(MissionError, match="not a cross-check"):
        validate(m, FakeTools(_outputs()), Agents())


def test_digest_is_unchanged_for_missions_without_gates_or_owners() -> None:
    m = compile_objective(GEARS, now=NOW, template="gear_train_investigation")
    before = m.definition_digest()
    m.cross_checks.append(CrossCheck(id="x", description="x", left="S2.a", right="S3.b"))
    m.cross_checks.pop()
    assert m.definition_digest() == before
    m.cross_checks[0].owner = "mathematics"
    assert m.definition_digest() != before  # a non-default owner is bound by the digest


@EXTRAS
def test_team_mission_on_the_real_engines(client: Any, auth: dict[str, str]) -> None:
    r = client.post("/api/v1/missions", headers=auth,
                    json={"objective": GEARS, "template": TEAM, "research": False})  # fmt: skip
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    assert client.post(f"/api/v1/missions/{mid}/start", headers=auth).status_code == 202
    m = _wait(client, auth, mid, {"completed", "completed_with_issues", "failed"})
    steps = {s["id"]: s for s in m["steps"]}
    assert steps["S2"]["status"] == "completed" and steps["S4"]["status"] == "completed", steps
    cc = {c["id"]: c for c in m["cross_check_results"]}
    # the data analysis agent's regression of the real solver's samples matches the
    # mathematics agent's calculation and the solver's own speed
    assert cc["trajectory_speed"]["status"] == "passed", cc
    assert cc["trajectory_speed"]["observed"] == pytest.approx(-600.0, rel=1e-6)
    assert cc["centre_1_2"]["status"] == "passed" and cc["output_speed"]["status"] == "passed"
    assert [h["status"] for h in m["handoffs"]] == ["valid", "valid", "valid"]
    assert [g["id"] for g in m["gate_results"]] == ["centre_1_2"]
    agents = {a["agent"]: a for a in m["outcome"]["agents"]}
    assert agents["data_analysis"]["steps_completed"] == 1
    assert agents["verification"]["gates_passed"] == 1
    assert m["status"] == ("completed" if VERIFIED else "completed_with_issues")


@EXTRAS
def test_a_repeat_mission_is_offered_the_verified_outcome_of_the_first(
    client: Any, auth: dict[str, str]
) -> None:
    body = {"objective": GEARS, "template": TEAM, "research": False}
    first = client.post("/api/v1/missions", headers=auth, json=body).json()
    assert first["memory_used"] == []
    client.post(f"/api/v1/missions/{first['id']}/start", headers=auth)
    done = _wait(client, auth, first["id"], {"completed", "completed_with_issues", "failed"})
    kept = done["outcome"].get("memory") or []
    second = client.post("/api/v1/missions", headers=auth, json=body).json()
    offered = second["memory_used"]
    assert [o["id"] for o in offered] == kept[:1], (kept, offered)
    assert first["id"] in offered[0]["missions"] and "earlier verified run" in offered[0]["why"]


@EXTRAS
def test_a_stated_value_that_contradicts_the_standard_relation_is_caught_on_real_engines(
    client: Any, auth: dict[str, str]
) -> None:
    """Real engines, no fixtures. 70.5 mm is buildable (the Reality Engine accepts it), but it
    is not m(z1+z2)/2 = 70 mm for these unshifted gears: the Verification agent's gate stops the
    solver run and everything after it. (75 mm is refused by the Reality Engine itself: its
    contact ratio would be negative.)"""

    def run(centre: str) -> dict[str, Any]:
        objective = GEARS.replace("module 2 mm", f"module 2 mm, centre distance {centre} mm")
        r = client.post("/api/v1/missions", headers=auth,
                        json={"objective": objective, "template": TEAM, "research": False})  # fmt: skip
        assert r.status_code == 201, r.text
        client.post(f"/api/v1/missions/{r.json()['id']}/start", headers=auth)
        return _wait(client, auth, r.json()["id"], {"completed", "completed_with_issues", "failed"})

    m = run("70.5")
    steps = {s["id"]: s for s in m["steps"]}
    assert steps["S1"]["status"] == "completed", steps["S1"]
    gate = {g["id"]: g for g in m["gate_results"]}["centre_1_2"]
    assert gate["status"] == "failed" and gate["owner"] == "verification"
    assert gate["observed"] == pytest.approx(70.5) and gate["expected"] == pytest.approx(70.0)
    assert steps["S2"]["error"]["code"] == "verification_gate_failed"
    assert steps["S4"]["error"]["root_cause"]["gate"] == "centre_1_2"
    assert m["status"] == "failed" and not m["verification"]["objective_achieved"]
    agents = {a["agent"]: a for a in m["outcome"]["agents"]}
    assert agents["verification"]["gates_failed"] == 1

    refused = run("75")  # the engine's own validation, reported as it happened
    s1 = refused["steps"][0]
    assert s1["status"] == "failed" and "contact ratio" in s1["error"]["message"]


@pytest.mark.skipif(VERIFIED, reason="the path without the optional scientific extras")
def test_without_independent_verification_the_team_does_not_build_on_an_unverified_result(
    client: Any, auth: dict[str, str]
) -> None:
    """Without the extras the calculation cannot verify itself: the simulation and the trajectory
    analysis that depend on it are skipped with that root cause, and nothing is remembered."""
    body = {"objective": GEARS, "template": TEAM, "research": False}
    mid = client.post("/api/v1/missions", headers=auth, json=body).json()["id"]
    client.post(f"/api/v1/missions/{mid}/start", headers=auth)
    m = _wait(client, auth, mid, {"completed", "completed_with_issues", "failed"})
    steps = {s["id"]: s for s in m["steps"]}
    assert steps["S1"]["status"] == "completed" and steps["S3"]["status"] == "check_failed"
    assert steps["S2"]["status"] == "skipped" and steps["S4"]["status"] == "skipped"
    assert steps["S4"]["error"]["root_cause"]["step"] == "S3", steps["S4"]["error"]
    assert m["status"] == "failed" and not m["verification"]["objective_achieved"]
    assert not m["outcome"].get("memory")
