"""The report of an investigation as Markdown."""

from __future__ import annotations

import re
from typing import Any
from unicodedata import category

from vector.inquiry import evidence, record


def _line(text: str) -> str:
    """Owner text and tool text inside a table or a list: one line, no table or HTML signs."""
    one = "".join(c for c in " ".join(str(text).split()) if category(c) not in ("Cf", "Cc"))
    one = one.replace("&", "&amp;").replace("<", "&lt;").replace("`", "'")
    return re.sub(r"([\\|\[\]!])", r"\\\1", one)


def _say(x: Any) -> str:
    return f"{x:.6g}" if isinstance(x, float) else _line(str(x))


def write(state: dict[str, Any]) -> str:
    out = [f"# {_line(state['title'])}", "", f"**Question:** {_line(state['question'])}", "",
           f"**Status of the model:** {record.standing(state)}", ""]  # fmt: skip
    cited = {s["id"]: s for s in state["sources"]}
    for stage in record.STAGES:
        rows = [e for e in state["entries"] if e["stage"] == stage]
        left = state["waived"].get(stage)
        runs = state["runs"] if stage == "simulation" else []
        if not rows and not left and not runs:
            continue
        out += [f"## {stage.capitalize()}", ""]
        if left and not rows:
            out += [f"Left out: {_line(left)}", ""]
        for e in rows:
            marks = [*e["sources"], *e["refs"]]
            who = "" if evidence.owner(e) else " (written by VECTOR)"
            out.append(
                f"- **[{evidence.LABELS[e['label']].name}]** {_line(e['text'])}"
                + (f" ({', '.join(map(_line, marks))})" if marks else "")
                + who
            )
            if e["because"]:
                out.append(f"  - {_line(e['because'])}")
        if rows:
            out.append("")
        if runs:
            out += ["| Run | Model | Settings | Results | State |", "|---|---|---|---|---|"]
            for r in runs:
                put = ", ".join(f"{_line(k)} {_say(v)}" for k, v in list(r["settings"].items())[:8])
                got = ", ".join(f"{_line(k)} {_say(v)}" for k, v in list(r["outputs"].items())[:6])
                was = "finished" if r["ok"] else f"failed: {_line(r['error'])[:160]}"
                again = f", retest of {r['retests']}" if r["retests"] else ""
                out.append(f"| {r['id']} | {_line(r['tool'])} | {put} | {got} | {was}{again} |")
            out.append("")
    if state["checks"]:
        out += ["## Checks", "", "| Check | Output | VECTOR | Reference | Absolute error | "
                "Relative error | Allowed | Against | Result |",
                "|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
        for c in state["checks"]:
            rel = "–" if c["relative"] is None else f"{100 * c['relative']:+.3g} %"
            out.append(
                f"| {c['id']} | {_line(c['output'])} | {_say(c['value'])} | {_say(c['reference'])}"
                f" | {c['absolute']:+.4g} | {rel} | ±{c['tolerance_pct']:g} % | {c['against']} | "
                f"{'passed' if c['passed'] else 'failed'}"
                + ("" if evidence.owner(c) else ", reference not confirmed by the owner")
                + " |"
            )
        out.append("")
    if state["measurements"]:
        out += ["## Measurements (entered by the owner)", ""]
        for m in state["measurements"]:
            sd = "" if m["sd"] is None else f" ± {m['sd']:g}"
            out.append(f"- {m['id']}: {_line(m['what'])} = {m['value']:g}{sd} {_line(m['unit'])}, "
                       f"{_line(m['how'])} ({_line(m['set'])})")  # fmt: skip
        out.append("")
    if state["failures"]:
        out += ["## What failed and what changed", ""]
        for f in state["failures"]:
            out.append(f"- {f['id']} ({f['check'] or f['run']}, {f['status']}): {_line(f['what'])}")
            for key, name in (("why", "Why"), ("change", "Change"), ("retest", "Run again")):
                if f[key]:
                    out.append(f"  - {name}: {_line(f[key])}")
        out.append("")
    if cited:
        out += ["## Sources", ""]
        for s in cited.values():
            read = "" if s["read"] else " (not read by the owner)"
            out.append(f"- {s['id']} [{s['kind']}] {_line(s['title'])}. {_line(s['ref'])}{read}")
        out.append("")
    out.append("Simulated results are calculations. Only entries marked experimental, reproduced "
               "or validated rest on a measurement or a reference that the owner named; VECTOR "
               "does not check that a source says what is quoted from it.")  # fmt: skip
    return "\n".join(out)
