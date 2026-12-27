"""When will it be finished? Critical path (what depends on what), then only so many tasks side by
side, then the same many times with durations drawn between least and most."""

from __future__ import annotations

import datetime as dt
import heapq
import random
import statistics
from typing import Any

from vector.projects.plan import CLOSED, day, order, waits_for

RUNS, FEWEST, WORK = 300, 60, 36_000  # long projects get fewer runs: about a second in all
#: spread of a task whose least and most were not given
LOW, HIGH = 0.8, 1.6
#: finished tasks with their time before the own pace counts
ENOUGH = 5
#: up to this many open tasks the slack of each is tried out by planning again
PROVEN = 150
EPS = 1e-9


class Calendar:
    """Working days: 0.0 is the start of the first working day from ``begin`` on."""

    def __init__(self, begin: dt.date, week: list[int], free: list[str]) -> None:
        self.week, self.free = set(week), {dt.date.fromisoformat(d) for d in free}
        self.days: list[dt.date] = []
        self._next = begin

    def works(self, d: dt.date) -> bool:
        return d.weekday() in self.week and d not in self.free

    def _reach(self, n: int) -> None:
        guard = 0
        while len(self.days) <= n:
            if self.works(self._next):
                self.days.append(self._next)
                guard = 0
            self._next += dt.timedelta(days=1)
            guard += 1
            if guard > 3000:
                raise ValueError("there is hardly a working day in this calendar")

    def begins(self, x: float) -> dt.date:
        i = int(x + 1e-6)
        self._reach(i)
        return self.days[i]

    def ends(self, x: float) -> dt.date:
        """The day on which work that ends at x is done."""
        i = max(0, int(-(-(x - 1e-6) // 1)) - 1)
        self._reach(i)
        return self.days[i]

    def between(self, a: dt.date, b: dt.date) -> int:
        """Working days from a up to b, b not counted."""
        n, d = 0, a
        while d < b:
            n += self.works(d)
            d += dt.timedelta(days=1)
        return n


def paths(ids: list[str], needs: dict[str, list[str]], days: dict[str, float]
          ) -> tuple[dict[str, float], dict[str, float], float]:  # fmt: skip
    """Earliest starts, slack, and length without any limit on how many run at once."""
    first: dict[str, float] = {}
    for k in ids:
        first[k] = max((first[n] + days[n] for n in needs[k]), default=0.0)
    end = max((first[k] + days[k] for k in ids), default=0.0)
    last = dict.fromkeys(ids, end)
    for k in reversed(ids):
        for n in needs[k]:
            last[n] = min(last[n], last[k] - days[k])
    return first, {k: last[k] - days[k] - first[k] for k in ids}, end


def tails(ids: list[str], needs: dict[str, list[str]], days: dict[str, float]) -> dict[str, float]:
    """Length of the longest way from the start of a task to the end."""
    out = {k: days[k] for k in ids}
    for k in reversed(ids):
        for n in needs[k]:
            out[n] = max(out[n], days[n] + out[k])
    return out


def level(ids: list[str], needs: dict[str, list[str]], days: dict[str, float], people: int,
          running: set[str]) -> dict[str, float]:  # fmt: skip
    """Starts when at most ``people`` tasks run at once: whenever someone is free the ready task
    with the longest way behind it begins. What already runs goes on."""
    rank = tails(ids, needs, days)
    after: dict[str, list[str]] = {k: [] for k in ids}
    left = {}
    for k in ids:
        left[k] = len(needs[k])
        for n in needs[k]:
            after[n].append(k)
    ready = [(k not in running, -rank[k], i, k) for i, k in enumerate(ids) if left[k] == 0]
    heapq.heapify(ready)
    place = {k: i for i, k in enumerate(ids)}
    busy: list[tuple[float, str]] = []
    start: dict[str, float] = {}
    now = 0.0
    while ready or busy:
        while ready and (len(busy) < people or not ready[0][0]):
            k = heapq.heappop(ready)[3]
            start[k] = now
            heapq.heappush(busy, (now + days[k], k))
        now = busy[0][0]
        while busy and busy[0][0] <= now + EPS:
            k = heapq.heappop(busy)[1]
            for a in after[k]:
                left[a] -= 1
                if left[a] == 0:
                    heapq.heappush(ready, (a not in running, -rank[a], place[a], a))
    return start


def followed(ids: list[str], needs: dict[str, list[str]], days: dict[str, float],
             start: dict[str, float], people: int) -> dict[str, list[str]]:  # fmt: skip
    """What each task waits for in a levelled plan: its needs, and the task the same person did
    before it."""
    last: list[tuple[float, str]] = []  # when each person is free, and after what
    out = {}
    for k in sorted(ids, key=lambda x: (start[x], start[x] + days[x])):
        out[k] = list(needs[k])
        free = [p for p in last if p[0] <= start[k] + EPS]
        if free:
            p = max(free, key=lambda p: (p[1] in needs[k], p[0]))
            p = max(free) if p[0] < start[k] - EPS else p
            last.remove(p)
            if p[1] not in out[k]:
                out[k].append(p[1])
        last.append((start[k] + days[k], k))
    return out


def room(ids: list[str], links: dict[str, list[str]], days: dict[str, float],
         start: dict[str, float]) -> dict[str, float]:  # fmt: skip
    """How much later each task may end while the plan, in its order, still ends on time."""
    end = max((start[k] + days[k] for k in ids), default=0.0)
    late = dict.fromkeys(ids, end)
    for k in sorted(ids, key=lambda x: (start[x], start[x] + days[x]), reverse=True):
        for n in links[k]:
            late[n] = min(late[n], late[k] - days[k])
    return {k: max(0.0, late[k] - start[k] - days[k]) for k in ids}


def proven(room_: dict[str, float], ids: list[str], needs: dict[str, list[str]],
           days: dict[str, float], people: int, running: set[str]) -> dict[str, float]:  # fmt: skip
    """The room of each task tried out: a longer task can change who does what next, and then the
    plan may end later although its old order had room. Halved until the end holds."""
    if len(ids) > PROVEN:
        return room_
    start = level(ids, needs, days, people, running)
    end = max((start[k] + days[k] for k in ids), default=0.0)
    out = dict(room_)
    for k in ids:
        for _ in range(5):
            if out[k] <= EPS:
                break
            d = {**days, k: days[k] + out[k]}
            at = level(ids, needs, d, people, running)
            if max(at[x] + d[x] for x in ids) <= end + 1e-6:
                break
            out[k] = out[k] / 2 if out[k] > 0.5 else 0.0
        else:
            out[k] = 0.0
    return out


def chain(ids: list[str], needs: dict[str, list[str]], days: dict[str, float],
          start: dict[str, float]) -> list[str]:  # fmt: skip
    """The tasks that hold the end, backwards: each began when something it needs, or someone
    who was busy, became free."""
    if not ids:
        return []
    end = {k: start[k] + days[k] for k in ids}
    k: str | None = max(ids, key=lambda x: end[x])
    by_end = sorted((e, x) for x, e in end.items())
    out: list[str] = []
    while k is not None:
        out.append(k)
        if start[k] <= EPS:
            break
        held = [n for n in needs[k] if abs(end[n] - start[k]) < 1e-6]
        k = (held or [x for e, x in by_end if abs(e - start[out[-1]]) < 1e-6 and x != k]
             or [None])[0]  # type: ignore[list-item]  # fmt: skip
    return out[::-1]


def pace(tasks: list[dict[str, Any]]) -> tuple[float | None, int]:
    """Median of time spent over time estimated, once enough tasks are finished."""
    r = [t["spent"] / t["days"] for t in tasks if t["status"] == "done" and t["spent"]]
    return (statistics.median(r) if len(r) >= ENOUGH else None), len(r)


def forecast(s: dict[str, Any], today: dt.date | None = None, runs: int = 0, seed: int = 1
             ) -> dict[str, Any]:  # fmt: skip
    today = today or dt.date.today()
    runs = runs or max(FEWEST, min(RUNS, WORK // max(1, len(s["tasks"]))))
    begin = max(today, day(s["start"]))
    cal = Calendar(begin, s["week"], s["free"])
    tasks = [t for t in s["tasks"] if t["status"] not in CLOSED]
    of = {t["id"]: t for t in tasks}
    needs = {t["id"]: waits_for(s, t) for t in tasks}
    ids = [k for k in order(s["tasks"]) if k in of]
    factor, counted = pace(s["tasks"])
    f = factor or 1.0
    running = {t["id"] for t in tasks if t["status"] == "doing"}
    gone = {k: float(cal.between(day(of[k]["started"]), begin)) for k in running}

    def rest(k: str, d: float) -> float:
        # what has overrun its estimate needs at least another fifth of it, or half a day
        return max(d - gone[k], min(0.5, 0.2 * d), 0.2 * of[k]["days"]) if k in running else d

    days = {k: rest(k, of[k]["days"] * f) for k in ids}
    free_end = paths(ids, needs, days)[2]
    start = level(ids, needs, days, s["people"], running)
    links = followed(ids, needs, days, start, s["people"])
    slack = proven(room(ids, links, days, start), ids, needs, days, s["people"], running)
    end = max((start[k] + days[k] for k in ids), default=0.0)
    held = chain(ids, links, days, start)
    # the same with drawn durations
    rng = random.Random(seed)  # noqa: S311 - a model
    given = sum(t["low"] is not None or t["high"] is not None for t in tasks)
    ends, goals = [], {m["id"]: [k for k in ids if of[k]["milestone"] == m["id"]]
                       for m in s["milestones"]}  # fmt: skip
    seen: dict[str, list[float]] = {m: [] for m in goals}
    often = dict.fromkeys(ids, 0)
    for _ in range(runs if ids else 0):
        d = {}
        for k in ids:
            t = of[k]
            lo = t["low"] if t["low"] is not None else LOW * t["days"]
            hi = t["high"] if t["high"] is not None else HIGH * t["days"]
            d[k] = rest(k, f * (rng.triangular(lo, hi, t["days"]) if hi > lo else t["days"]))
        at = level(ids, needs, d, s["people"], running)
        ends.append(max(at[k] + d[k] for k in ids))
        for k in chain(ids, needs, d, at):
            often[k] += 1
        for m, inside in goals.items():
            if inside:
                seen[m].append(max(at[k] + d[k] for k in inside))
    ends.sort()

    def share(q: float, x: list[float]) -> str | None:
        return cal.ends(x[min(len(x) - 1, int(q * len(x)))]).isoformat() if x else None

    work = sum(days.values())
    done = [t for t in s["tasks"] if t["status"] == "done"]
    all_ = [t for t in s["tasks"] if t["status"] != "dropped"]
    whole = sum(t["days"] for t in all_)
    part = sum(t["days"] for t in done)
    part += sum(min(0.9 * of[k]["days"], gone[k] / f) for k in running)
    stones = []
    for m in s["milestones"]:
        inside, x = goals[m["id"]], sorted(seen[m["id"]])
        mine = [t for t in all_ if t["milestone"] == m["id"]]
        plan = max((start[k] + days[k] for k in inside), default=None)
        due = day(m["due"]) if m["due"] else None
        stones.append({
            "id": m["id"], "title": m["title"], "due": m["due"], "tasks": len(mine),
            "done": sum(t["status"] == "done" for t in mine),
            "plan": cal.ends(plan).isoformat() if plan is not None else None,
            "likely": share(0.8, x),
            "chance": sum(cal.ends(v) <= due for v in x) / len(x) if due and x else None,
        })  # fmt: skip
    ready = sorted((k for k in ids if of[k]["status"] == "open" and not needs[k]),
                   key=lambda k: (start[k], slack[k]))  # fmt: skip
    return {
        "today": today.isoformat(), "days": end, "days_free": free_end,
        # nothing can be shorter than the longest way, nor than the work shared out evenly
        "bound": max(free_end, work / s["people"]),
        "end": cal.ends(end).isoformat() if ids else None,
        # how likely the planned date is to hold: a plan of best guesses is usually too early
        "end_chance": sum(cal.ends(v) <= cal.ends(end) for v in ends) / len(ends)
        if ends else None,
        "p50": share(0.5, ends), "p80": share(0.8, ends), "p95": share(0.95, ends),
        "work_days": work, "progress": part / whole if whole else 0.0,
        "pace": factor, "pace_of": counted, "ranges_given": given, "runs": len(ends),
        "tasks": {k: {"from": cal.begins(start[k]).isoformat(),
                      "to": cal.ends(start[k] + days[k]).isoformat(),
                      "x": round(start[k], 4), "days": round(days[k], 4),
                      "slack": round(slack[k], 4),
                      "chain": k in held,
                      "often": round(often[k] / len(ends), 3) if ends else 0.0} for k in ids},
        "chain": held, "milestones": stones, "ready": ready,
        "counts": {x: sum(t["status"] == x for t in s["tasks"])
                   for x in ("open", "doing", "blocked", "done", "dropped")},
    }  # fmt: skip
