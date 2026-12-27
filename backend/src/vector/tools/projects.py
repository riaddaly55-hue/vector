"""Long projects as tools (Directive #4, capability 15; ``vector.projects``).

* ``project.board`` reads (R0): the projects, or one with its tasks, forecast and decisions.
* ``project.edit`` writes to the local database (R1). There is no action that deletes: that is a
  route of the owner's HUD. Methods and limits: docs/projects.md.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal

from pydantic import Field

from vector.projects import example, plan, report, schedule
from vector.projects.plan import PlanError
from vector.projects.store import PlanStore
from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError

READ, WRITE = "project.read", "project.write"
Key = Annotated[str, Field(max_length=200)]
Date = Annotated[str, Field(max_length=10)]
Days = Annotated[float, Field(gt=0, le=1000, allow_inf_nan=False)]


class ProjectOut(Out):
    tool: str
    data: dict[str, Any]
    text: str


class Projects:
    """What the tools need from the application; ``tools`` and ``memory`` are set after it."""

    def __init__(self, db: Any) -> None:
        self.store = PlanStore(db)
        self.tools: Any = None
        self.memory: Any = None
        self._last: tuple[str, dict[str, Any]] | None = None

    async def forecast(self, s: dict[str, Any]) -> dict[str, Any]:
        """The forecast of a plan; the last one is kept, as a change is followed by a look."""
        seen = json.dumps([str(dt.date.today()), {k: v for k, v in s.items() if k != "log"}])
        if self._last is None or self._last[0] != seen:
            self._last = (seen, await asyncio.to_thread(schedule.forecast, s))
        return self._last[1]


class BoardArgs(Args):
    project: Key = Field(default="", description="id or name; empty: the only one, or a list")
    find: str = Field(default="", max_length=200, description="only tasks with these words")
    status: Literal["", "open", "ready", "doing", "blocked", "done", "dropped"] = ""
    part: str = Field(default="", max_length=80)
    report: bool = False


class NewTask(Args):
    title: str = Field(min_length=1, max_length=200)
    days: Days | None = Field(default=None, description="working days, most likely")
    low: Days | None = None
    high: Days | None = None
    needs: list[Key] = Field(
        default_factory=list, max_length=60,
        description="what must be done first: ids (T3), titles, or #2 for the second of this list",
    )  # fmt: skip
    part: str = Field(default="", max_length=80)
    milestone: str = Field(default="", max_length=120)
    note: str = Field(default="", max_length=4000)


class EditArgs(Args):
    action: Literal["create", "example", "add", "change", "state", "link", "milestone", "decide",
                    "settings"]  # fmt: skip
    project: Key = Field(default="", description="id or name; empty when there is only one")
    # create, settings
    name: str = Field(default="", max_length=200)
    goal: str = Field(default="", max_length=2000)
    start: Date = Field(default="", description="like 2026-05-31")
    people: int | None = Field(default=None, ge=1, le=50, description="tasks side by side")
    week: list[int] | None = Field(default=None, max_length=7, description="0 is Monday")
    free: list[Date] | None = Field(default=None, max_length=400)
    # create, add
    tasks: list[NewTask] = Field(default_factory=list, max_length=500)
    lines: str = Field(
        default="", max_length=60_000,
        description="tasks, one a line: title | days or least-likely-most | needs | part | "
        "milestone; #2 is the second line",
    )  # fmt: skip
    # change, state, link
    task: Key = ""
    title: str = Field(default="", max_length=200)
    days: Days | None = None
    low: Days | None = None
    high: Days | None = None
    needs: list[Key] | None = Field(default=None, max_length=60)
    part: str | None = Field(default=None, max_length=80)
    note: str | None = Field(default=None, max_length=4000)
    milestone: str | None = Field(default=None, max_length=120)
    status: Literal["", "open", "doing", "blocked", "done", "dropped"] = ""
    why: str = Field(default="", max_length=2000)
    on: Date = ""
    spent: Days | None = Field(default=None, description="working days it really took")
    link: Literal["execution", "investigation", "address"] = "address"
    ref: str = Field(default="", max_length=500)
    # milestone
    due: Date = ""
    # decide
    what: str = Field(default="", max_length=1000)
    instead: str = Field(default="", max_length=1000)
    replaces: str = Field(default="", max_length=10)
    about: list[Key] = Field(default_factory=list, max_length=60)


def _service(ctx: ToolContext) -> Projects:
    if ctx.projects is None:
        raise ToolError("unavailable", "projects are not configured", status=503)
    svc: Projects = ctx.projects
    return svc


async def _board(a: BoardArgs, ctx: ToolContext) -> ProjectOut:
    svc = _service(ctx)
    store = svc.store
    rows = store.all()
    if not a.project and len(rows) != 1:
        text = "There is no project yet." if not rows else f"{len(rows)} projects: " + "; ".join(
            f"{r['name']} ({r['done']}/{r['tasks']} done)" for r in rows[:10])  # fmt: skip
        return ProjectOut(tool="project.board", data={"projects": rows}, text=text)
    key = store.find(a.project)
    name, s = store.get(key)
    f = await svc.forecast(s)
    ready, words = set(f["ready"]), a.find.casefold().split()

    def shown(t: dict[str, Any]) -> bool:
        state = t["id"] in ready if a.status == "ready" else a.status in ("", t["status"])
        held = f"{t['id']} {t['title']} {t['note']}".casefold()
        return state and all(w in held for w in words) and a.part.casefold() in t["part"].casefold()

    tasks = [t for t in s["tasks"] if shown(t)]
    data = {"projects": rows, "id": key, "name": name, "forecast": f,
            "project": {**s, "tasks": tasks}}  # fmt: skip
    text = report.brief(name, s, f)
    if a.find or a.status or a.part:
        text = f"{name}: {len(tasks)} of {len(s['tasks'])} tasks" + (
            ": " + "; ".join(f"{t['id']} {t['title']}" for t in tasks[:12]) if tasks else ""
        ) + "."  # fmt: skip
    if a.report:
        data["report"] = report.write(name, s, f)
    return ProjectOut(tool="project.board", data=data, text=text)


def _tasks(a: EditArgs) -> list[dict[str, Any]]:
    if a.tasks and a.lines.strip():
        raise PlanError("give the tasks as a list or as lines, not both")
    return [t.model_dump() for t in a.tasks] or plan.lines(a.lines)


def _set_up(s: dict[str, Any], a: EditArgs, ctx: ToolContext) -> None:
    given = {"start": a.start, "people": a.people, "week": a.week, "free": a.free,
             "goal": a.goal or None}  # fmt: skip
    if any(v not in (None, "") for v in given.values()):
        plan.settings(s, ctx.actor, **given)  # type: ignore[arg-type]


def _title_of(a: EditArgs, ctx: ToolContext) -> str:
    """What a link points to must exist here."""
    if a.link == "execution":
        rec = _service(ctx).tools.get_record(a.ref)
        if rec.status != "completed":
            raise PlanError("this run did not finish")
        return a.title or str(rec.tool_id)
    if a.link == "investigation":
        if ctx.lab is None:
            raise PlanError("the laboratory is not configured")
        return a.title or str(ctx.lab.store.get(a.ref)["title"])
    return a.title


def _remember(svc: Projects, key: str, name: str, d: dict[str, Any], ctx: ToolContext) -> str:
    """The owner's decisions are also a memory of the project, so that chat recalls them."""
    if svc.memory is None or not ctx.actor.startswith("user:"):
        return ""
    if ctx.tainted:
        return " It is not kept in memory: it was made from retrieved text, not said by you."
    try:
        got = svc.memory.remember(
            f"Decision in {name}: {d['what']} Because: {d['why']}"[:500],
            actor=ctx.actor, kind="decision", project_id=key,
        )  # fmt: skip
        return (
            " It is in the memory of the project too."
            if got.created or got.reinforced or got.superseded
            else ""
        )
    except Exception as exc:  # the project keeps the decision; memory is a copy
        return f" The memory did not take it: {str(exc)[:120]}."


async def _edit(a: EditArgs, ctx: ToolContext) -> ProjectOut:
    svc = _service(ctx)
    by = "retrieved text" if ctx.tainted and not ctx.actor.startswith("user:") else ctx.actor
    if a.action in ("create", "example"):
        demo = a.action == "example"
        s = plan.new(example.GOAL if demo else a.goal, a.start)
        if demo:
            plan.add(s, plan.lines(example.TASKS), by)
            for what, why, instead in example.DECISIONS:
                plan.decide(s, what, why, by, instead=instead)
            plan.settings(s, by, people=2)
        elif a.tasks or a.lines.strip():
            plan.add(s, _tasks(a), by)
        _set_up(s, a, ctx)
        plan.within(s)
        name = a.name or (example.NAME if demo else "")
        key = svc.store.create(name, s, by)
        return await _said(svc, key, name, s, "Project opened.", [t["id"] for t in s["tasks"]])
    key, ref = svc.store.find(a.project), ""
    if a.action == "link":
        ref = _title_of(a, ctx)

    def work(s: dict[str, Any]) -> tuple[str, list[str], Any]:
        got = change(s)
        plan.within(s)  # refused before it is kept
        return got

    def change(s: dict[str, Any]) -> tuple[str, list[str], Any]:
        if a.action == "add":
            made = plan.add(s, _tasks(a), by)
            return f"{len(made)} added.", [t["id"] for t in made], None
        if a.action == "change":
            given = {k: getattr(a, k) for k in plan.FIELDS
                     if getattr(a, k) is not None and k in a.model_fields_set}  # fmt: skip
            if not given:
                raise PlanError("say what changes")
            t = plan.edit(s, a.task, given, by)
            return f"{t['id']} changed.", [t["id"]], None
        if a.action == "state":
            t = plan.move(s, a.task, a.status, by, why=a.why, on=a.on, spent=a.spent)
            return f"{t['id']} {t['title']}: {t['status']}.", [t["id"]], None
        if a.action == "link":
            t = plan.link(s, a.task, a.link, a.ref, ref, by)
            return f"Linked to {t['id']}.", [t["id"]], None
        if a.action == "milestone":
            m = plan.milestone(s, a.title, a.due, by, a.milestone or "")
            return f"Milestone {m['id']} {m['title']}.", [m["id"]], None
        if a.action == "decide":
            d = plan.decide(s, a.what, a.why, by, instead=a.instead, replaces=a.replaces,
                            tasks=a.about)  # fmt: skip
            return f"Decision {d['id']} kept.", [d["id"]], d
        _set_up(s, a, ctx)
        return "Settings changed.", [], None

    name, s, (said, changed, made) = svc.store.change(key, work)
    if made is not None:
        said += _remember(svc, key, name, made, ctx)
    return await _said(svc, key, name, s, said, changed)


async def _said(
    svc: Projects, key: str, name: str, s: dict[str, Any], said: str, changed: list[str]
) -> ProjectOut:
    f = await svc.forecast(s)
    text = f"{said} {report.brief(name, s, f)}"
    data = {"id": key, "name": name, "changed": changed}
    return ProjectOut(tool="project.edit", data=data, text=text)


Handler = Callable[[Any, ToolContext], Awaitable[ProjectOut]]


def _guard(fn: Handler) -> Handler:
    async def run(a: Any, ctx: ToolContext) -> ProjectOut:
        try:
            return await fn(a, ctx)
        except ValueError as exc:
            raise ToolError("invalid_params", str(exc) or "not possible") from exc

    return run


def _health(ctx: ToolContext) -> tuple[str, list[str]]:
    if ctx.projects is None:
        return "unavailable", ["projects are not configured"]
    return "available", []


ARGS: dict[str, type[Args]] = {"board": BoardArgs, "edit": EditArgs}


def _tool(key: str, name: str, text: str, fn: Handler, cap: str) -> Tool:
    writes = cap == WRITE
    return Tool(
        define(
            id=f"project.{key}", name=name, category="engineering", description=text,
            input_model=ARGS[key], output_model=ProjectOut, capabilities=(cap,),
            risk=1 if writes else 0, side_effect="local_write" if writes else "none",
            status="implemented", timeout_s=60, version="0.1.0", idempotent=not writes,
            limits=Limits(max_output_bytes=6_000_000),
            documentation="Methods and limits in docs/projects.md.",
        ),
        ARGS[key], ProjectOut, _guard(fn), lambda _a, _c: [(cap, None)],
        lambda _a, out: ("tool", out.tool.replace(".", ":"), None, [out.text]), _health,
    )  # fmt: skip


def project_tools() -> list[Tool]:
    return [
        _tool("board", "Project board", "Where a long project stands: tasks, what can start now, "
              "critical chain, forecast of the end, milestones, decisions; or the list of "
              "projects.", _board, READ),
        _tool("edit", "Change a project", "Open a long project or change it: add tasks with "
              "duration and what they need, set a task running, done or blocked, set milestones, "
              "keep a decision with its reason, link a result, open the generic example.",
              _edit, WRITE),
    ]  # fmt: skip
