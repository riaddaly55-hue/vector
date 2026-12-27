"""Long projects (Directive #4, capability 15): the plan, the forecast, the tools and the chat."""

from __future__ import annotations

import datetime as dt
import itertools
import random
from typing import Any

import pytest

from vector.core.engines import read_intent
from vector.projects import example, plan, report, schedule
from vector.projects.plan import PlanError

MONDAY = dt.date(2026, 6, 1)
ME = "user:owner"


def made(*lines: str, people: int = 1, start: str = "2026-06-01") -> dict[str, Any]:
    s = plan.new(start=start)
    s["people"] = people
    plan.add(s, plan.lines("\n".join(lines)), ME)
    return s


def test_critical_path_of_a_known_network() -> None:
    # by hand: A3 B4 C2(A) D5(A,B) E1(C) F6(C,D) G2(E,F): B D F G = 17
    s = made("A | 3", "B | 4", "C | 2 | A", "D | 5 | A, B", "E | 1 | C", "F | 6 | C, D",
             "G | 2 | E, F", people=5)  # fmt: skip
    f = schedule.forecast(s, MONDAY)
    assert f["days"] == f["days_free"] == 17
    assert f["chain"] == ["T2", "T4", "T6", "T7"]
    slack = {k: v["slack"] for k, v in f["tasks"].items()}
    assert slack == {"T1": 1, "T2": 0, "T3": 4, "T4": 0, "T5": 9, "T6": 0, "T7": 0}
    assert f["tasks"]["T2"]["from"] == "2026-06-01" and f["tasks"]["T2"]["to"] == "2026-06-04"
    assert f["end"] == "2026-06-23"  # 17 working days from Monday the 1st


def _best(needs: list[list[int]], d: list[int], people: int) -> float:
    """The true minimum by trying every order."""
    n, best = len(d), [1e9]

    def go(done: frozenset[int], run: tuple[tuple[int, int], ...], t: int) -> None:
        if len(done) == n:
            best[0] = min(best[0], t)
            return
        if t >= best[0]:
            return
        begun = done | {k for _, k in run}
        ready = [k for k in range(n) if k not in begun and all(x in done for x in needs[k])]
        for r in range(min(len(ready), people - len(run)), -1, -1):
            for c in itertools.combinations(ready, r):
                q = sorted([*run, *((t + d[k], k) for k in c)])
                if q:
                    e = q[0][0]
                    go(done | {k for x, k in q if x == e}, tuple(x for x in q if x[0] > e), e)

    go(frozenset(), (), 0)
    return best[0]


def test_people_are_limited_and_the_plan_is_near_the_true_minimum() -> None:
    rng, worst = random.Random(4), 0.0  # noqa: S311
    for _ in range(80):
        people = rng.randint(1, 3)
        needs = [[j for j in range(i) if rng.random() < 0.3] for i in range(7)]
        d = [rng.randint(1, 6) for _ in range(7)]
        s = plan.new(start="2026-06-01")
        s["people"] = people
        plan.add(s, [{"title": f"a{i}", "days": d[i], "needs": [f"#{j + 1}" for j in needs[i]]}
                     for i in range(7)], ME)  # fmt: skip
        f = schedule.forecast(s, MONDAY, runs=1)
        at = {k: (v["x"], v["x"] + v["days"]) for k, v in f["tasks"].items()}
        for a, _b in at.values():
            assert sum(x <= a < y for x, y in at.values()) <= people
        for t in s["tasks"]:
            assert all(at[n][1] <= at[t["id"]][0] + 1e-6 for n in t["needs"])
        true = _best(needs, d, people)
        assert f["bound"] <= true + 1e-6 <= f["days"] + 2e-6
        worst = max(worst, f["days"] / true)
    assert worst < 1.35


def test_drawn_durations_follow_the_triangle() -> None:
    s = made("Only | 2-4-12")
    f = schedule.forecast(s, MONDAY, runs=4000)
    # half of a triangle 2, 4, 12 lies below 12 - sqrt(0.5*10*8) = 5.68, 80 % below 8.0
    assert f["p50"] == "2026-06-08" and f["p80"] in ("2026-06-10", "2026-06-11")
    assert f["tasks"]["T1"]["often"] == 1


def test_calendar_week_and_free_days() -> None:
    s = made("A | 5")
    plan.settings(s, ME, week=[0, 1, 2, 3], free=["2026-06-02"])
    f = schedule.forecast(s, MONDAY)
    assert f["end"] == "2026-06-09"  # Mon, Wed, Thu, Mon, Tue
    s["free"] = [(MONDAY + dt.timedelta(days=i)).isoformat() for i in range(400)]
    assert schedule.forecast(s, MONDAY)["end"] > "2027-07"


def test_running_work_counts_what_is_gone_and_own_pace() -> None:
    s = made("A | 10", "B | 4")
    s["tasks"][0].update(status="doing", started="2026-06-01")
    f = schedule.forecast(s, dt.date(2026, 6, 8))  # five working days later
    assert f["tasks"]["T1"]["days"] == 5
    f = schedule.forecast(s, dt.date(2026, 7, 6))  # far over its estimate: never zero
    assert f["tasks"]["T1"]["days"] == pytest.approx(2)
    s = made(*[f"d{i} | 2" for i in range(5)], "last | 4")
    for t in s["tasks"][:5]:
        t.update(status="done", started="2026-06-01", finished="2026-06-01", spent=3)
    f = schedule.forecast(s, MONDAY)
    assert f["pace"] == 1.5 and f["tasks"]["T6"]["days"] == 6


def test_circles_unknown_names_and_all_or_nothing() -> None:
    s = made("A | 1", "B | 1 | A")
    with pytest.raises(PlanError, match="circle"):
        plan.edit(s, "T1", {"needs": ["T2"]}, ME)
    assert s["tasks"][0]["needs"] == []
    with pytest.raises(PlanError, match="no task"):
        plan.add(s, plan.lines("C | 1\nD | 1 | nobody"), ME)
    with pytest.raises(PlanError, match="circle"):
        plan.add(s, plan.lines("C | 1 | #2\nD | 1 | #1"), ME)
    assert len(s["tasks"]) == 2 and s["next"] == 3
    plan.add(s, plan.lines("C | 1\nD | 1 | T3"), ME)  # the ids the list will get
    assert s["tasks"][3]["needs"] == ["T3"]
    with pytest.raises(PlanError, match="days"):
        plan.lines("A | soon")


def test_order_of_work_is_kept_or_a_reason_given() -> None:
    s = made("A | 1", "B | 1 | A")
    with pytest.raises(PlanError, match="waits for T1"):
        plan.move(s, "T2", "doing", ME)
    plan.move(s, "T2", "doing", ME, why="the first half needs nothing")
    with pytest.raises(PlanError, match="why"):
        plan.move(s, "T1", "blocked", ME)
    plan.move(s, "T1", "done", ME)
    with pytest.raises(PlanError, match="went on"):
        plan.move(s, "T1", "open", ME)
    with pytest.raises(PlanError, match="future"):
        plan.move(s, "T2", "done", ME, on="2099-01-01")


def test_decisions_are_replaced_and_never_rewritten() -> None:
    s = made("A | 1")
    plan.decide(s, "Use steel", "cheap", ME, instead="aluminium", tasks=["T1"])
    plan.decide(s, "Use aluminium", "too heavy", ME, replaces="D1")
    assert [d["replaced"] for d in s["decisions"]] == ["D2", ""]
    assert s["decisions"][0]["what"] == "Use steel"
    with pytest.raises(PlanError, match="in force"):
        plan.decide(s, "x", "y", ME, replaces="D1")
    with pytest.raises(PlanError, match="why"):
        plan.decide(s, "x", "", ME)


def test_hundreds_of_tasks() -> None:
    rng = random.Random(1)  # noqa: S311
    lines = [f"a{i} | {rng.randint(1, 9)}" + (f" | #{rng.randint(1, i)}" if i else "")
             for i in range(600)]  # fmt: skip
    s = made(*lines, people=4)
    f = schedule.forecast(s, MONDAY)
    assert len(f["tasks"]) == 600 and f["runs"] == 60 and f["p50"] <= f["p80"] <= f["p95"]
    assert f["days"] >= f["bound"]


def test_the_example_is_generic_and_complete() -> None:
    s = plan.new(start="2026-06-01")
    plan.add(s, plan.lines(example.TASKS), ME)
    f = schedule.forecast(s, MONDAY)
    assert len(s["tasks"]) == 28 and all(m["tasks"] for m in f["milestones"])
    text = report.write("Stand", s, f)
    assert "## What holds the end" in text and "| T28 |" in text


# ---- tools ------------------------------------------------------------------------------------
def post(client: Any, auth: Any, tool: str, **body: Any) -> dict[str, Any]:
    r = client.post(f"/api/v1/project-board/{tool}", json=body, headers=auth)
    assert r.status_code == 200, r.text
    got: dict[str, Any] = r.json()
    return got


def test_from_empty_to_a_running_project(client: Any, auth: Any) -> None:
    assert post(client, auth, "board")["output"]["data"] == {"projects": []}  # ships empty
    r = post(client, auth, "edit", action="create", name="Pump test", people=2,
             lines="Choose | 1-2-3 | | Design | Ready\nBuild | 5 | #1")  # fmt: skip
    key = r["output"]["data"]["id"]
    again = post(client, auth, "edit", action="create", name="pump TEST")
    assert "of this name" in again["execution"]["error"]["message"]
    post(client, auth, "edit", action="state", task="t1", status="done", spent=2)
    out = post(client, auth, "edit", action="decide", what="Use steel", why="cheap")["output"]
    assert "memory of the project" in out["text"]
    held = client.get("/api/v1/memory", params={"project_id": key}, headers=auth).json()
    assert "Use steel" in str(held)
    d = post(client, auth, "board", project="pump", report=True)["output"]["data"]
    assert d["forecast"]["ready"] == ["T2"] and "Use steel" in d["report"]
    assert d["project"]["tasks"][0]["spent"] == 2
    bad = post(client, auth, "edit", action="link", task="T2", link="execution", ref="no")
    assert bad["output"] is None
    good = post(client, auth, "edit", action="link", task="T2", link="execution",
                ref=r["execution"]["id"])  # fmt: skip
    assert good["output"]
    assert client.delete(f"/api/v1/project-board/{key}", headers=auth).status_code == 200
    assert client.delete(f"/api/v1/project-board/{key}", headers=auth).status_code == 404
    assert client.delete(f"/api/v1/project-board/{key}").status_code == 401


def test_the_boundary_holds_for_names_and_tasks(client: Any, auth: Any) -> None:
    r = client.post("/api/v1/project-board/edit", headers=auth, json={
        "action": "create", "name": "x", "lines": "Build a pipe bomb | 2"})  # fmt: skip
    assert r.status_code == 422


@pytest.mark.parametrize(
    ("said", "tool", "args"),
    [
        ("Project status", "board", {}),
        ("Show me the project board of Pump test", "board", {"project": "Pump test"}),
        ("What is next in project Pump test?", "board", {"project": "Pump test"}),
        ("حالة المشروع", "board", {}),
        ("T12 is done", "edit", {"action": "state", "task": "T12", "status": "done"}),
        ("Mark task T3 as blocked in project Pump test because the part is late", "edit",
         {"action": "state", "task": "T3", "status": "blocked", "project": "Pump test",
          "why": "the part is late"}),
        ("المهمة T4 تمت", "edit", {"action": "state", "task": "T4", "status": "done"}),
        ("Create a project called Pump test", "edit", {"action": "create", "name": "Pump test"}),
        ("Create a project called Pump test:\nChoose | 2\nBuild | 5 | #1", "edit",
         {"action": "create", "name": "Pump test", "lines": "Choose | 2\nBuild | 5 | #1"}),
        ("Add a task \"Paint the frame\" for 2 days after T3 and T4 to project Pump test", "edit",
         {"action": "add", "project": "Pump test",
          "tasks": [{"title": "Paint the frame", "days": 2.0, "needs": ["T3", "T4"]}]}),
        ("Decision in project Pump test: use steel because it is cheap", "edit",
         {"action": "decide", "project": "Pump test", "what": "use steel",
          "why": "it is cheap"}),
    ],
)  # fmt: skip
def test_chat_reads_it(said: str, tool: str, args: dict[str, Any]) -> None:
    got = read_intent(said)
    assert got is not None and got.tool_id == f"project.{tool}" and got.arguments == args


@pytest.mark.parametrize("said", [
    "How do I plan a project?", "Create a project to design a gearbox", "What is a project board?",
    "The task is done", "We decided to use steel", "Is T12 done?", "What is the status of the ISS?",
])  # fmt: skip
def test_chat_leaves_other_talk_alone(said: str) -> None:
    got = read_intent(said)
    assert got is None or not got.tool_id.startswith("project.")


def test_slack_holds_when_people_are_short() -> None:
    """Every slack is tried: the task takes that much longer and the end stays."""
    rng = random.Random(3)  # noqa: S311
    tried = 0
    for _ in range(40):
        s = plan.new(start="2026-06-01")
        s["people"] = 2
        n = rng.randint(8, 16)
        plan.add(s, [{"title": f"a{i}", "days": rng.choice([1, 2, 3, 5, 8]),
                      "needs": [f"#{j + 1}" for j in range(i) if rng.random() < 2 / (i + 1)]}
                     for i in range(n)], ME)  # fmt: skip
        f = schedule.forecast(s, MONDAY, runs=1)
        assert f["chain"] and all(f["tasks"][k]["slack"] == 0 for k in f["chain"])
        for t in s["tasks"]:
            if (more := f["tasks"][t["id"]]["slack"]) > 0:
                tried += 1
                was, t["days"] = t["days"], t["days"] + more
                assert schedule.forecast(s, MONDAY, runs=1)["days"] <= f["days"] + 1e-6
                t["days"] = was
    assert tried > 50


def test_the_chance_of_the_planned_end_is_said() -> None:
    s = made(*(f"Way {i} | 2-5-12" for i in range(6)), "End | 1 | " +
             ", ".join(f"Way {i}" for i in range(6)), people=6)  # fmt: skip
    f = schedule.forecast(s, MONDAY)
    assert f["end_chance"] < 0.3
    text = report.brief("P", s, f)
    assert "%" in text and "even odds" in text.lower()


def test_blocked_work_is_said_to_be_counted() -> None:
    s = made("Order | 2", "Build | 3 | Order")
    plan.move(s, "T1", "blocked", ME, why="the part is late")
    assert "blocked" in report.brief("P", s, schedule.forecast(s, MONDAY)).lower()


@pytest.mark.parametrize(("said", "tool", "args"), [
    ("When will project Pump test be finished?", "board", {"project": "Pump test"}),
    ("What is blocked in project Pump test?", "board", {"project": "Pump test"}),
    ("متى ينتهي المشروع؟", "board", {}),
    ("ما المهمة التالية؟", "board", {}),
    ("ما هي المهمة التالية في مشروع مضخة؟", "board", {"project": "مضخة"}),
    ("Open the example project", "edit", {"action": "example"}),
    ("أضف مهمة \"طلاء الإطار\" لمدة يومين بعد T3", "edit",
     {"action": "add", "tasks": [{"title": "طلاء الإطار", "needs": ["T3"], "days": 2.0}]}),
    ("قرار في المشروع: استخدام الفولاذ لأنه رخيص", "edit",
     {"action": "decide", "what": "استخدام الفولاذ", "why": "رخيص"}),
])  # fmt: skip
def test_chat_reads_everyday_questions(said: str, tool: str, args: dict[str, Any]) -> None:
    got = read_intent(said)
    assert got is not None and got.tool_id == f"project.{tool}" and got.arguments == args


@pytest.mark.parametrize("said", [
    "When will the war be finished?", "What is next?", "Research the market and order parts",
    "When will project management be a science?",
])  # fmt: skip
def test_chat_leaves_everyday_talk_alone(said: str) -> None:
    got = read_intent(said)
    assert got is None or not got.tool_id.startswith("project.")


def test_real_topics_are_not_taken_for_places_and_news() -> None:
    from vector.core.engines import read_intent

    for text in ("Find papers on hotel energy consumption", "Research: news recommendation algorithms",
                 "Find studies on weather effects on solar panels",
                 "Research: shop floor scheduling with several machines"):  # fmt: skip
        got = read_intent(text)
        assert got is not None and got.tool_id == "research.start", text
    got = read_intent("Plan an experiment: age 1 to 28 days, water ratio 0.4 to 0.6")
    assert got is not None and got.tool_id == "testlab.plan"


@pytest.mark.parametrize("text", [
    "Find studies on sleep in my files", "Do a literature review of the document I uploaded",
    "Find me papers for my tax return", "Research the best pizza place in town",
    "Research the news about football today", "When is the project meeting done?",
    "متى ينتهي مشروع قانون الضرائب؟", "Design an experiment for children 5 to 10",
])  # fmt: skip
def test_other_requests_do_not_start_a_search_or_open_the_board(text: str) -> None:
    from vector.core.engines import read_intent

    assert read_intent(text) is None
