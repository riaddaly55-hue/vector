"""A project as text: where it stands, what comes next, what was decided."""

from __future__ import annotations

import re
from typing import Any

from vector.projects.plan import waits_for


def _cell(x: Any) -> str:
    """One line of plain text: nothing in it becomes a heading, a link, a picture or a tag."""
    text = re.sub(r"([\\`*_\[\]<>|])", r"\\\1", " ".join(str(x).split()))
    return re.sub(r"^(\d{0,9})([#+\-=~.)])(?=[\s#=~\-]|$)", r"\1\\\2", text)


def _chance(p: float) -> str:
    return "under 1 %" if p < 0.01 else "over 99 %" if p > 0.99 else f"{p:.0%}"


def brief(name: str, s: dict[str, Any], f: dict[str, Any]) -> str:
    c = f["counts"]
    total = sum(c.values()) - c["dropped"]
    if not total:
        return f"{name}: no tasks yet."
    text = f"{name}: {c['done']} of {total} tasks done ({f['progress']:.0%} of the work)"
    if f["end"]:
        text += f", {c['doing']} running, {c['blocked']} blocked. Planned end {f['end']}"
        if f["end_chance"] is not None:
            text += f" (chance {_chance(f['end_chance'])}), even odds by {f['p50']}, " \
                    f"80 % by {f['p80']}"  # fmt: skip
    text += "."
    if c["blocked"]:
        text += (f" The {'blocked task counts' if c['blocked'] == 1 else 'blocked tasks count'} "
                 "as if work could go on today, so the end may be later.")  # fmt: skip
        names = [f"{t['id']} {t['title']} ({t['why']})" if t["why"] else f"{t['id']} {t['title']}"
                 for t in s["tasks"] if t["status"] == "blocked"]  # fmt: skip
        text += " Blocked: " + "; ".join(names[:5]) + "."
    if f["ready"]:
        of = {t["id"]: t["title"] for t in s["tasks"]}
        text += " Next: " + "; ".join(f"{k} {of[k]}" for k in f["ready"][:3]) + "."
    return text


def write(name: str, s: dict[str, Any], f: dict[str, Any]) -> str:
    of = {t["id"]: t for t in s["tasks"]}
    out = [
        f"# {_cell(name)}",
        "",
        *([_cell(s["goal"]), ""] if s["goal"] else []),
        _cell(brief(name, s, f)),
        "",
    ]
    if f["end"]:
        out += [
            f"Forecast of {f['today']}: {f['days']:.1f} working days with {s['people']} "
            f"side by side; {f['days_free']:.1f} if everything could run at once. "
            f"From {f['runs']} runs with drawn durations: half by {f['p50']}, 95 % by {f['p95']}. "
            + (f"Finished tasks took {f['pace']:.2f} times their estimate; that is counted in."
               if f["pace"] else "The own pace is not known yet: estimates are taken as they are."),
            "",
        ]  # fmt: skip
    if f["milestones"]:
        out += ["## Milestones", "", "| Milestone | Due | Planned | 80 % chance by | Chance to "
                "hold | Done |", "|---|---|---|---|---|---|"]  # fmt: skip
        for m in f["milestones"]:
            chance = "–" if m["chance"] is None else f"{m['chance']:.0%}"
            out.append(f"| {_cell(m['title'])} | {m['due'] or '–'} | {m['plan'] or '–'} | "
                       f"{m['likely'] or '–'} | {chance} | {m['done']}/{m['tasks']} |")  # fmt: skip
        out.append("")
    if f["chain"]:
        out += ["## What holds the end", ""]
        out += [f"- {k} {_cell(of[k]['title'])}: {f['tasks'][k]['from']} to {f['tasks'][k]['to']}"
                for k in f["chain"]] + [""]  # fmt: skip
    stuck = [t for t in s["tasks"] if t["status"] == "blocked"]
    if stuck:
        out += ["## Blocked", ""] + [
            f"- {t['id']} {_cell(t['title'])}: {_cell(t['why'])}" for t in stuck
        ]
        out.append("")
    if s["decisions"]:
        out += ["## Decisions", ""]
        for d in s["decisions"]:
            gone = f" (replaced by {d['replaced']})" if d["replaced"] else ""
            out.append(f"- **{d['id']}** {d['at'][:10]}{gone}: {_cell(d['what'])} "
                       f"Because: {_cell(d['why'])}"
                       + (f" Not taken: {_cell(d['instead'])}" if d["instead"] else "")
                       )  # fmt: skip
        out.append("")
    if s["tasks"]:
        out += ["## Tasks", "", "| | Task | Part | State | Days | Needs | From | To |",
                "|---|---|---|---|---|---|---|---|"]  # fmt: skip
        for t in s["tasks"]:
            p = f["tasks"].get(t["id"])
            a, b = (p["from"], p["to"]) if p else (t["started"] or "–", t["finished"] or "–")
            state = t["status"]
            if state == "open":
                state = "waiting" if waits_for(s, t) else "ready"
            out.append(f"| {t['id']} | {_cell(t['title'])} | {_cell(t['part'])} | {state} | "
                       f"{t['days']:g} | {', '.join(t['needs'])} | {a} | {b} |")  # fmt: skip
    return "\n".join(out).rstrip() + "\n"
