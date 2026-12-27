"""The plan of a project as plain JSON. Every change goes through a function that keeps the rules:
ids never move, nothing needs itself, decisions are replaced and never rewritten."""

from __future__ import annotations

import datetime as dt
import math
import re
from collections.abc import Iterable
from typing import Any

STATUS = ("open", "doing", "blocked", "done", "dropped")
CLOSED = ("done", "dropped")
MOST_TASKS, MOST_NEEDS, MOST_MILESTONES, MOST_DECISIONS, MOST_LOG = 1500, 60, 100, 1000, 400
MOST_LINKS = 50
LINKS = ("execution", "investigation", "address")


class PlanError(ValueError):
    pass


def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def day(text: str) -> dt.date:
    try:
        d = dt.date.fromisoformat(text)
    except ValueError as exc:
        raise PlanError(f"{text[:20]!r} is not a date like 2026-05-31") from exc
    if not 2000 <= d.year <= 2100:
        raise PlanError("dates lie between 2000 and 2100")
    return d


def new(goal: str = "", start: str = "") -> dict[str, Any]:
    return {
        "goal": goal.strip()[:2000],
        "start": day(start).isoformat() if start else dt.date.today().isoformat(),
        "people": 1,
        "week": [0, 1, 2, 3, 4],
        "free": [],
        "tasks": [],
        "milestones": [],
        "decisions": [],
        "log": [],
        "next": 1,
    }


def _log(s: dict[str, Any], by: str, text: str) -> None:
    s["log"].append({"at": _now(), "by": by, "text": text[:300]})
    del s["log"][:-MOST_LOG]


def task(s: dict[str, Any], key: str) -> dict[str, Any]:
    k = key.strip().upper()
    for t in s["tasks"]:
        if t["id"] == k:
            found: dict[str, Any] = t
            return found
    raise PlanError(f"there is no task {key[:20]!r}")


def _milestone(s: dict[str, Any], key: str) -> dict[str, Any]:
    for m in s["milestones"]:
        if m["id"] == key.strip().upper() or m["title"].casefold() == key.strip().casefold():
            found: dict[str, Any] = m
            return found
    raise PlanError(f"there is no milestone {key[:40]!r}")


def _days(low: Any, days: Any, high: Any) -> tuple[float | None, float, float | None]:
    vals = [None if v is None else float(v) for v in (low, days, high)]
    if vals[1] is None:
        vals[1] = 1.0
    if any(v is not None and not (math.isfinite(v) and 0 < v <= 1000) for v in vals):
        raise PlanError("a task takes more than 0 and at most 1000 working days")
    lo, mid, hi = vals
    assert mid is not None
    if (lo is not None and lo > mid) or (hi is not None and hi < mid):
        raise PlanError("least, likely and most days must rise")
    return lo, mid, hi


def order(tasks: Iterable[dict[str, Any]]) -> list[str]:
    """Ids so that everything needed comes first; names a circle when there is one."""
    needs = {t["id"]: list(t["needs"]) for t in tasks}
    after: dict[str, list[str]] = {k: [] for k in needs}
    left = {k: len(v) for k, v in needs.items()}
    for k, v in needs.items():
        for n in v:
            after[n].append(k)
    out = [k for k, n in left.items() if n == 0]
    for k in out:
        for a in after[k]:
            left[a] -= 1
            if left[a] == 0:
                out.append(a)
    if len(out) < len(needs):
        inside = {k for k, n in left.items() if n > 0}
        k = next(iter(inside))
        way: list[str] = []
        while k not in way:
            way.append(k)
            k = next(n for n in needs[k] if n in inside)
        circle = [*way[way.index(k) :], k]
        raise PlanError("these need each other in a circle: " + " → ".join(reversed(circle[:12])))
    return out


def _resolve(s: dict[str, Any], names: Iterable[str], batch: list[dict[str, Any]],
             own: str) -> list[str]:  # fmt: skip
    """Ids from ids, "#3" (third line of what is added now) or titles."""
    known = {t["id"] for t in [*s["tasks"], *batch]}
    out: list[str] = []
    for raw in names:
        n = " ".join(str(raw).split())
        if not n:
            continue
        if n.upper() in known:
            got = n.upper()
        elif m := re.fullmatch(r"#(\d{1,4})", n):
            i = int(m[1]) - 1
            if not 0 <= i < len(batch):
                raise PlanError(f"{n} is not a line of this list")
            got = batch[i]["id"]
        else:
            same = [t["id"] for t in [*batch, *s["tasks"]] if t["title"].casefold() == n.casefold()]
            same = list(dict.fromkeys(same))
            if len(same) != 1:
                raise PlanError(
                    f"{own}: {n[:60]!r} is "
                    + ("no task of this project" if not same else "the name of several tasks")
                )
            got = same[0]
        if got not in out:
            out.append(got)
    if len(out) > MOST_NEEDS:
        raise PlanError(f"a task needs at most {MOST_NEEDS} others")
    return out


def add(s: dict[str, Any], items: list[dict[str, Any]], by: str) -> list[dict[str, Any]]:
    """Tasks at once; they may need each other. All or nothing."""
    if not items:
        raise PlanError("name at least one task")
    if len(s["tasks"]) + len(items) > MOST_TASKS:
        raise PlanError(f"a project holds at most {MOST_TASKS} tasks")
    made: list[dict[str, Any]] = []
    for i, x in enumerate(items):
        title = " ".join(str(x.get("title", "")).split())[:200]
        if not title:
            raise PlanError(f"task {i + 1} has no title")
        low, days, high = _days(x.get("low"), x.get("days"), x.get("high"))
        goal = str(x.get("milestone") or "").strip()
        if goal and not any(goal.casefold() == m["title"].casefold() or goal.upper() == m["id"]
                            for m in s["milestones"]):  # fmt: skip
            milestone(s, goal, "", by)
        made.append({
            "id": f"T{s['next'] + i}", "title": title, "note": str(x.get("note") or "")[:4000],
            "part": " ".join(str(x.get("part") or "").split())[:80],
            "low": low, "days": days, "high": high, "needs": [],
            "milestone": _milestone(s, goal)["id"] if goal else "",
            "status": "open", "why": "", "started": "", "finished": "", "spent": None, "links": [],
        })  # fmt: skip
    for t, x in zip(made, items, strict=True):
        t["needs"] = _resolve(s, x.get("needs") or [], made, t["title"][:60])
    order([*s["tasks"], *made])
    s["tasks"] += made
    s["next"] += len(made)
    _log(s, by, f"added {made[0]['id']} {made[0]['title']}" if len(made) == 1
         else f"added {len(made)} tasks, {made[0]['id']} to {made[-1]['id']}")  # fmt: skip
    return made


def lines(text: str) -> list[dict[str, Any]]:
    """Tasks written one per line: title | days or least-likely-most | needs | part | milestone."""
    out = []
    for n, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            continue
        cells = [c.strip() for c in raw.split("|")]
        if len(cells) > 5:
            raise PlanError(f"line {n}: title | days | needs | part | milestone")
        cells += [""] * (5 - len(cells))
        item: dict[str, Any] = {"title": cells[0], "part": cells[3], "milestone": cells[4]}
        if cells[1]:
            m = re.fullmatch(
                r"(\d+(?:[.,]\d+)?)(?:\s*-\s*(\d+(?:[.,]\d+)?)\s*-\s*(\d+(?:[.,]\d+)?))?\s*d?",
                cells[1],
            )
            if m is None:
                raise PlanError(f"line {n}: days are a number like 3 or a range like 2-3-6")
            a, b, c = (None if x is None else float(x.replace(",", ".")) for x in m.groups())
            item |= {"days": a} if b is None else {"low": a, "days": b, "high": c}
        item["needs"] = [x.strip() for x in re.split(r"[,،]", cells[2]) if x.strip()]
        out.append(item)
    return out


FIELDS = ("title", "note", "part", "low", "days", "high", "needs", "milestone")


def edit(s: dict[str, Any], key: str, fields: dict[str, Any], by: str) -> dict[str, Any]:
    t = task(s, key)
    made = {**t}
    for k, v in fields.items():
        if k not in FIELDS:
            raise PlanError(f"{k[:20]!r} cannot be changed")
        if k == "title":
            v = " ".join(str(v).split())[:200]
            if not v:
                raise PlanError("a task needs a title")
        elif k == "needs":
            v = _resolve(s, v, [], t["id"])
        elif k == "milestone":
            v = _milestone(s, str(v))["id"] if str(v or "").strip() else ""
        elif k in ("note", "part"):
            v = str(v or "")[:4000] if k == "note" else " ".join(str(v or "").split())[:80]
        made[k] = v
    if {"low", "days", "high"} & set(fields):
        if "days" in fields:  # the old range belonged to the old estimate
            made["low"], made["high"] = fields.get("low"), fields.get("high")
        made["low"], made["days"], made["high"] = _days(made["low"], made["days"], made["high"])
    order([made if x is t else x for x in s["tasks"]])
    t.update(made)
    _log(s, by, f"changed {t['id']}: {', '.join(fields)}")
    return t


def waits_for(s: dict[str, Any], t: dict[str, Any]) -> list[str]:
    held = {x["id"]: x["status"] for x in s["tasks"]}
    return [n for n in t["needs"] if held[n] not in CLOSED]


def move(s: dict[str, Any], key: str, status: str, by: str, *, why: str = "", on: str = "",
         spent: float | None = None) -> dict[str, Any]:  # fmt: skip
    """Set the state of a task. Starting before what it needs is done takes a reason; so do
    blocking and dropping."""
    t, date = task(s, key), day(on) if on else dt.date.today()
    if status not in STATUS:
        raise PlanError(f"states are {', '.join(STATUS)}")
    if date > dt.date.today():
        raise PlanError("this date lies in the future")
    left, why = waits_for(s, t), why.strip()[:1000]
    if status in ("doing", "done") and left and not why:
        raise PlanError(f"{t['id']} still waits for {', '.join(left[:8])}; "
                        "finish them, or say why it can go ahead")  # fmt: skip
    if status in ("blocked", "dropped") and not why:
        raise PlanError(f"say why {t['id']} is {status}")
    if status in ("open", "doing", "blocked") and t["status"] in CLOSED:
        began = [x["id"] for x in s["tasks"]
                 if t["id"] in x["needs"] and x["status"] in ("doing", "done")]  # fmt: skip
        if began and not why:
            raise PlanError(
                f"{', '.join(began[:8])} went on from {t['id']}: say why it is reopened"
            )
    if spent is not None and not (math.isfinite(spent) and 0 < spent <= 1000):
        raise PlanError("the time spent is more than 0 and at most 1000 working days")
    if status in ("doing", "done") and not t["started"]:
        t["started"] = date.isoformat()
    if status == "open":
        t["started"] = ""
    if status == "done":
        if date < day(t["started"]):
            t["started"] = date.isoformat()
        t["finished"], t["spent"] = date.isoformat(), spent
    elif t["finished"]:
        t["finished"], t["spent"] = "", None
    t["status"], t["why"] = status, why
    _log(s, by, f"{t['id']} {t['title'][:80]}: {status}" + (f" ({why})" if why else ""))
    return t


def link(s: dict[str, Any], key: str, kind: str, ref: str, title: str, by: str) -> dict[str, Any]:
    t, ref = task(s, key), ref.strip()[:500]
    if kind not in LINKS or not ref:
        raise PlanError(f"a link is one of {', '.join(LINKS)} with what it points to")
    if kind == "address" and not re.match(r"https?://[^\s]+$", ref):
        raise PlanError("an address begins with http:// or https://")
    if len(t["links"]) >= MOST_LINKS:
        raise PlanError(f"a task holds at most {MOST_LINKS} links")
    if not any(x["ref"] == ref for x in t["links"]):
        t["links"].append({"kind": kind, "ref": ref, "title": title.strip()[:200] or ref[:200]})
        _log(s, by, f"{t['id']}: result linked")
    return t


def milestone(s: dict[str, Any], title: str, due: str, by: str, key: str = "") -> dict[str, Any]:
    title = " ".join(title.split())[:120]
    date = day(due).isoformat() if due else ""
    if key:
        m = _milestone(s, key)
        m["title"], m["due"] = title or m["title"], date
    else:
        if not title:
            raise PlanError("a milestone needs a title")
        if any(m["title"].casefold() == title.casefold() for m in s["milestones"]):
            raise PlanError("there is a milestone of this name")
        if len(s["milestones"]) >= MOST_MILESTONES:
            raise PlanError(f"a project holds at most {MOST_MILESTONES} milestones")
        n = 1 + max((int(m["id"][1:]) for m in s["milestones"]), default=0)
        m = {"id": f"M{n}", "title": title, "due": date}
        s["milestones"].append(m)
    _log(s, by, f"milestone {m['id']} {m['title']}" + (f", due {date}" if date else ""))
    return m


def decide(s: dict[str, Any], what: str, why: str, by: str, *, instead: str = "",
           replaces: str = "", tasks: list[str] | None = None) -> dict[str, Any]:  # fmt: skip
    """A decision with its reason. It stays as written; a later one can take its place."""
    what, why = what.strip()[:1000], why.strip()[:2000]
    if not what or not why:
        raise PlanError("a decision needs what was decided and why")
    if len(s["decisions"]) >= MOST_DECISIONS:
        raise PlanError(f"a project holds at most {MOST_DECISIONS} decisions")
    old = None
    if replaces:
        old = next((d for d in s["decisions"] if d["id"] == replaces.strip().upper()), None)
        if old is None or old["replaced"]:
            raise PlanError(f"{replaces[:20]!r} is no decision that is in force")
    d = {"id": f"D{len(s['decisions']) + 1}", "at": _now(), "by": by, "what": what, "why": why,
         "instead": instead.strip()[:1000], "replaces": old["id"] if old else "", "replaced": "",
         "tasks": [task(s, k)["id"] for k in tasks or []], "memory": ""}  # fmt: skip
    if old:
        old["replaced"] = d["id"]
    s["decisions"].append(d)
    _log(s, by, f"decided {d['id']}: {what[:160]}")
    return d


def settings(s: dict[str, Any], by: str, *, start: str = "", people: int | None = None,
             week: list[int] | None = None, free: list[str] | None = None,
             goal: str | None = None) -> None:  # fmt: skip
    if start:
        s["start"] = day(start).isoformat()
    if people is not None:
        if not 1 <= people <= 50:
            raise PlanError("1 to 50 tasks run side by side")
        s["people"] = people
    if week is not None:
        days = sorted(set(week))
        if not days or any(not 0 <= d <= 6 for d in days):
            raise PlanError("working days are 0 (Monday) to 6 (Sunday), at least one")
        s["week"] = days
    if free is not None:
        if len(free) > 400:
            raise PlanError("at most 400 free days")
        s["free"] = sorted({day(d).isoformat() for d in free})
    if goal is not None:
        s["goal"] = goal.strip()[:2000]
    _log(s, by, "settings changed")


def within(s: dict[str, Any]) -> None:
    """Refuse a plan whose calendar would run out of years: all tasks one after the other."""
    days = sum(max(t["days"], t.get("most") or 0) for t in s["tasks"] if t["status"] not in CLOSED)
    if days * 7 / max(1, len(s["week"])) > 365_000:
        raise PlanError("the tasks of this project take more than a thousand years together")
