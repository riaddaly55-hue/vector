"""Wave 1, memory and specialist-agent lane: the mission memory lifecycle (repeat reinforces,
a changed outcome supersedes), inspection through the memory API, cross-mission retrieval
and the per-agent record of a finished mission. Offline and deterministic."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from vector.agents import mission_agent_work
from vector.api.app import AppContext
from vector.memory import MemoryService, SourceRef
from vector.memory.extraction import mission_key, mission_subject
from vector.missions.schema import CheckResult, CrossCheck, Mission, Step
from vector.persistence import Database

T0 = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
OBJECTIVE = "Design a two-gear reduction: driver 20 teeth, driven 40 teeth, input 1500 rpm."
VALUES = ["driver_teeth = 20", "driven_teeth = 40", "input_speed = 1500 rpm"]
RESULTS = ["S1 Gear ratio: ratio 2.0, output 750 rpm"]


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


@pytest.fixture
def mem(tmp_path: Path) -> Iterator[MemoryService]:
    db = Database.open(tmp_path / "mem.db")
    yield MemoryService(db, clock=Clock())
    db.close()


def observe(
    mem: MemoryService,
    mission_id: str,
    *,
    status: str = "completed",
    values: list[str] | None = None,
    objective: str = OBJECTIVE,
) -> Any:
    return mem.observe_mission(
        SourceRef(source_kind="task_result", privacy="personal"),
        mission_id=mission_id,
        title="Two-gear reduction",
        objective=objective,
        status=status,
        values=VALUES if values is None else values,
        results=RESULTS,
    )


def mission_records(mem: MemoryService, statuses: list[str]) -> list[Any]:
    return mem.list(statuses=statuses, all_projects=True, rule="mission_outcome")


# ---- key ---------------------------------------------------------------------------------


def test_mission_key_is_canonical() -> None:
    a = mission_key(VALUES, OBJECTIVE)
    b = mission_key(
        ["Input_Speed=1500  rpm", "driven_teeth = 40", "DRIVER_TEETH = 20"],
        "  design a two-gear reduction: driver 20 teeth, driven 40 teeth, input 1500 rpm ",
    )
    assert a == b
    assert a.startswith("values:driven_teeth=40;driver_teeth=20;input_speed=1500 rpm|objective:")
    assert mission_key(["driver_teeth = 21", *VALUES[1:]], OBJECTIVE) != a
    assert mission_key(VALUES, OBJECTIVE + " Use steel.") != a
    subject = mission_subject(VALUES, OBJECTIVE)
    assert subject.startswith("mission_key:") and "driver" not in subject


# ---- lifecycle ---------------------------------------------------------------------------


def test_repeat_reinforces_one_record_with_both_mission_refs(mem: MemoryService) -> None:
    first = observe(mem, "m-1")
    assert len(first.created) == 1
    rid = first.created[0]
    again = observe(
        mem, "m-2", values=list(reversed(VALUES)), objective=OBJECTIVE.upper()
    )  # same key, written differently
    assert again.created == [] and again.reinforced == [rid]
    (rec,) = mission_records(mem, ["active", "superseded"])
    assert rec.id == rid and rec.seen_count == 2
    assert rec.provenance["references"]["mission"] == "m-1"
    assert rec.provenance["missions"] == ["m-1", "m-2"]
    detail = mem.detail(rid)
    assert [s["quote"] for s in detail["sources"]] == [
        "Two-gear reduction (m-1)",
        "Two-gear reduction (m-2)",
    ]
    assert [v["change"] for v in detail["versions"]] == ["created", "reinforced", "reinforced"]
    # the same mission observed twice changes nothing
    dup = observe(mem, "m-2")
    assert dup.created == [] and dup.reinforced == [] and dup.skipped
    assert mem.get(rid).seen_count == 2
    # a different stated value is a different mission: a new record
    other = observe(mem, "m-3", values=["driver_teeth = 25", *VALUES[1:]])
    assert len(other.created) == 1 and other.created[0] != rid


def test_changed_status_supersedes_and_both_stay_inspectable(mem: MemoryService) -> None:
    old_id = observe(mem, "m-1").created[0]
    rep = observe(mem, "m-2", status="completed_with_issues")
    (new_id,) = rep.created
    assert rep.superseded == [old_id] and rep.conflicts == []
    old, new = mem.get(old_id), mem.get(new_id)
    assert old.status == "superseded" and old.superseded_by == new_id
    assert old.content and "(completed)" in old.content  # nothing overwritten
    assert new.status == "active" and new.value == "completed_with_issues"
    assert new.subject == old.subject
    links = mem.detail(new_id)["links"]
    assert any(x["to_id"] == old_id and x["relation"] == "supersedes" for x in links)
    assert mem.detail(old_id)["versions"][-1]["reason"].endswith("(newer mission outcome)")
    assert [r.id for r in mission_records(mem, ["superseded"])] == [old_id]
    assert [r.id for r in mission_records(mem, ["active"])] == [new_id]
    # the earlier mission id still finds its (superseded) record
    found = mem.list(statuses=["active", "superseded"], all_projects=True, mission_id="m-1")
    assert [r.id for r in found] == [old_id]
    # back to the first status: a third record supersedes the second
    third = observe(mem, "m-3")
    assert third.superseded == [new_id] and len(third.created) == 1


def test_cross_mission_retrieval_for_a_related_objective(mem: MemoryService) -> None:
    rid = observe(mem, "m-1").created[0]
    observe(mem, "m-2")
    got = mem.for_context(
        "Size a gear reduction for a 20 teeth driver at 1500 rpm",
        project_id=None,
        conversation_id=None,
    )
    hit = next(r for r in got if r.id == rid)
    assert hit.kind == "task_outcome" and hit.epistemic == "system_record"
    assert "driver_teeth = 20" in hit.content
    # after a superseding run only the current outcome is retrieved
    new_id = observe(mem, "m-3", status="completed_with_issues").created[0]
    ids = [
        r.id
        for r in mem.for_context(
            "gear reduction driver teeth", project_id=None, conversation_id=None
        )
    ]
    assert new_id in ids and rid not in ids


# ---- API ---------------------------------------------------------------------------------


def test_api_list_filter_inspect_delete_mission_memories(
    client: TestClient, auth: dict[str, str], ctx: AppContext
) -> None:
    mem: MemoryService = ctx.core.memory
    rid = observe(mem, "m-1").created[0]
    observe(mem, "m-2")
    mem.remember("I prefer metric units", actor="user:owner", kind="preference")
    url = "/api/v1/memory"
    everything = client.get(url, headers=auth, params={"all_projects": True}).json()["items"]
    assert len(everything) == 2
    by_rule = client.get(
        url, headers=auth, params={"all_projects": True, "rule": "mission_outcome"}
    ).json()["items"]
    assert [i["id"] for i in by_rule] == [rid]
    assert by_rule[0]["provenance"]["missions"] == ["m-1", "m-2"]
    assert "digest" not in by_rule[0] and "terms" not in by_rule[0]
    by_kind = client.get(
        url, headers=auth, params={"all_projects": True, "kind": "task_outcome"}
    ).json()["items"]
    assert [i["id"] for i in by_kind] == [rid]
    for mission in ("m-1", "m-2"):
        hit = client.get(
            url, headers=auth, params={"all_projects": True, "mission_id": mission}
        ).json()["items"]
        assert [i["id"] for i in hit] == [rid]
    assert (
        client.get(url, headers=auth, params={"all_projects": True, "mission_id": "m-9"}).json()[
            "items"
        ]
        == []
    )
    sources = client.get(f"{url}/{rid}/sources", headers=auth).json()["items"]
    assert [s["quote"] for s in sources] == [
        "Two-gear reduction (m-1)",
        "Two-gear reduction (m-2)",
    ]
    # superseded outcomes are listed on request
    new_id = observe(mem, "m-3", status="failed").created[0]
    sup = client.get(
        url,
        headers=auth,
        params={"all_projects": True, "rule": "mission_outcome", "status": "superseded"},
    ).json()["items"]
    assert [i["id"] for i in sup] == [rid] and sup[0]["superseded_by"] == new_id
    # delete is audited, wipes content and is not re-learned from a repeat
    gone = client.request("DELETE", f"{url}/{new_id}", headers=auth, json={"reason": "wrong"})
    assert gone.status_code == 200 and gone.json()["status"] == "deleted"
    entry = next(a for a in ctx.guardian.audit.recent(20) if a.action == "memory.delete")
    assert entry.outcome == "ok" and entry.payload == {"memory_id": new_id, "reason": "wrong"}
    assert mem.get(new_id).content == ""
    again = observe(mem, "m-4", status="failed")
    assert again.created == [] and again.skipped
    deleted = client.get(
        url, headers=auth, params={"all_projects": True, "mission_id": "m-3", "status": "deleted"}
    ).json()["items"]
    assert [i["id"] for i in deleted] == [new_id] and deleted[0]["content"] == ""
    missing = client.request("DELETE", f"{url}/{new_id}", headers=auth)
    assert missing.status_code == 404
    latest = next(a for a in ctx.guardian.audit.recent(20) if a.action == "memory.delete")
    assert latest.outcome == "refused" and latest.payload["code"] == "not_found"


# ---- specialist-agent record -------------------------------------------------------------


def _mission() -> Mission:
    now = T0

    def step(sid: str, owner: str, tool: str, status: str, checks: list[str]) -> Step:
        return Step(
            id=sid,
            title=f"step {sid}",
            owner=owner,
            tool_id=tool,
            epistemic="calculated",
            status=status,  # type: ignore[arg-type]
            check_results=[
                CheckResult(id=f"{sid}c{i}", description="c", status=s)  # type: ignore[arg-type]
                for i, s in enumerate(checks)
            ],
        )

    return Mission(
        id="m-7",
        title="t",
        objective="o",
        template="dynamic",
        steps=[
            step("S1", "mechanical", "gear.ratio", "completed", ["passed", "passed"]),
            step("S2", "simulation", "sim.run", "check_failed", ["passed", "failed"]),
            step("S3", "mechanical", "gear.ratio", "failed", []),
            step("S4", "analysis", "calc.eval", "refused", []),
            step("S5", "analysis", "calc.eval", "skipped", []),
            step("S6", "mechanical", "cad.part", "completed", ["not_evaluable"]),
        ],
        cross_checks=[
            CrossCheck(id="X1", description="d", left="S1.output.rpm", right="S2.result.rpm"),
            CrossCheck(id="X2", description="d", left="S1.ratio", right="S6.ratio"),
            CrossCheck(id="X3", description="d", left="S2.a", right="S5.b"),
        ],
        cross_check_results=[
            CheckResult(id="X1", description="d", status="passed"),
            CheckResult(id="X2", description="d", status="failed"),
            CheckResult(id="X3", description="d", status="not_evaluable"),
            CheckResult(id="X9", description="no definition", status="passed"),
        ],
        status="completed_with_issues",
        created_at=now,
        updated_at=now,
    )


def test_agent_mission_work() -> None:
    m = _mission()
    work = mission_agent_work(m)
    assert work.mission_id == "m-7" and work.mission_status == "completed_with_issues"
    by = {w.agent: w for w in work.agents}
    # the Verification agent owns every cross-check by default and answers for each one it
    # can attribute to steps (it runs no steps itself)
    assert [w.agent for w in work.agents] == ["mechanical", "simulation", "analysis",
                                              "verification"]  # fmt: skip
    ver = by["verification"]
    attributed = len(m.cross_check_results) - 1  # one compares no step: unattributed
    assert ver.steps_assigned == 0 and attributed == (
        ver.cross_checks_passed + ver.cross_checks_failed + ver.cross_checks_not_evaluable
    )
    mech, sim, ana = by["mechanical"], by["simulation"], by["analysis"]
    assert mech.step_ids == ["S1", "S3", "S6"] and mech.tools == ["gear.ratio", "cad.part"]
    assert (mech.steps_assigned, mech.steps_run, mech.steps_completed, mech.steps_failed) == (
        3,
        3,
        2,
        1,
    )
    assert (mech.checks_passed, mech.checks_failed, mech.checks_not_evaluable) == (2, 0, 1)
    # X1 (S1 vs S2) passed; X2 (S1 vs S6, both mechanical) failed, counted once
    assert (mech.cross_checks_passed, mech.cross_checks_failed) == (1, 1)
    assert (sim.steps_run, sim.steps_completed, sim.steps_failed) == (1, 0, 1)
    assert (sim.checks_passed, sim.checks_failed) == (1, 1)
    assert (sim.cross_checks_passed, sim.cross_checks_failed, sim.cross_checks_not_evaluable) == (
        1,
        0,
        1,
    )
    assert (ana.steps_run, ana.steps_refused, ana.steps_not_run) == (0, 1, 1)
    assert ana.cross_checks_not_evaluable == 1 and ana.cross_checks_passed == 0
    assert work.unattributed_cross_checks == {"passed": 1, "failed": 0, "not_evaluable": 0}
    # deterministic, and the JSON dump of the mission gives the same record
    assert mission_agent_work(m) == work
    assert mission_agent_work(m.model_dump(mode="json")).as_dict() == work.as_dict()
    # duck-typed: plain objects work too
    plain = SimpleNamespace(
        id="p",
        status="completed",
        steps=[SimpleNamespace(id="S1", owner="a", tool_id="t", status="completed")],
    )
    (only,) = mission_agent_work(plain).agents
    assert (only.steps_completed, only.checks_passed, only.cross_checks_passed) == (1, 0, 0)
