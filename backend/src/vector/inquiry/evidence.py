"""What a statement in an investigation may be called, and what it must bring for that.

The labels are never raised silently: a simulated result stays simulated however often it is
repeated, and only a measurement entered by the owner makes a result experimental."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Label:
    id: str
    name: str
    needs: str  # in words, shown to the owner


LABELS = {
    x.id: x
    for x in (
        Label("fact", "known fact", "a source"),
        Label("law", "established physical law", "a source"),
        Label("method", "published method", "a source"),
        Label("design", "engineering design", "nothing more: it is a choice, not a finding"),
        Label("improvement", "improvement", "what it is better than, and by which run or source"),
        Label("combination", "novel combination", "at least two sources for its parts"),
        Label("hypothesis", "hypothesis", "how it could be shown to be wrong"),
        Label("principle", "candidate principle", "a hypothesis that passed a check"),
        Label("invention", "candidate invention", "the search for earlier work, or that none was "
              "made; whether it is new is never decided here"),
        Label("simulated", "simulated result", "a finished run"),
        Label("experimental", "experimental result", "a measurement and a statement, both "
              "by the owner"),
        Label("reproduced", "reproduced result", "two measurements from different sets that agree"),
        Label("validated", "validated result", "a passed check of a run, within 20 % or less, "
              "against a measurement or a source that the owner named"),
    )
}  # fmt: skip


class LabelError(ValueError):
    pass


#: a wider agreement than this shows nothing
CLOSE_PCT = 20.0


def owner(item: dict[str, Any]) -> bool:
    """Was this written by the owner, not by a model or an agent? (Kept since version 0.2.)"""
    return str(item.get("by", "user:owner")).startswith("user:")


def confirmed(check: dict[str, Any]) -> bool:
    """A passed check that counts: close, against a reference the owner stands for that was not
    changed after a failure, and not the value that the model was repaired to meet."""
    return (bool(check["passed"]) and owner(check) and check["tolerance_pct"] <= CLOSE_PCT
            and not check.get("fitted") and "corrected" not in check)  # fmt: skip


def allow(
    label: str,
    entry: dict[str, Any],
    state: dict[str, Any],
) -> None:
    """Refuse the entry when it does not bring what its label needs."""
    if label not in LABELS:
        raise LabelError(f"{label[:40]!r} is no label; use one of {', '.join(LABELS)}")
    runs = {r["id"]: r for r in state["runs"]}
    checks = {c["id"]: c for c in state["checks"]}
    measured = {m["id"]: m for m in state["measurements"]}
    sources = entry.get("sources", [])
    refs = entry.get("refs", [])
    text = str(entry.get("because", "")).strip()

    def need(ok: bool) -> None:
        if not ok:
            x = LABELS[label]
            raise LabelError(f"a {x.name} needs {x.needs}")

    if label in ("fact", "law", "method"):
        need(bool(sources))
    elif label == "improvement":
        need(bool(text) and bool(sources or _some(refs, runs)))
    elif label == "combination":
        need(len(set(sources)) >= 2)
    elif label in ("hypothesis", "invention"):
        need(bool(text))
    elif label == "principle":
        need(any(confirmed(checks[r]) for r in refs if r in checks))
    elif label == "simulated":
        need(any(runs[r]["ok"] for r in refs if r in runs))
    elif label == "experimental":
        need(_some(refs, measured) and owner(entry))
    elif label == "reproduced":
        need(owner(entry) and agree([measured[r] for r in refs if r in measured]))
    elif label == "validated":
        need(any(confirmed(checks[r]) for r in refs if r in checks))


def _some(refs: Iterable[str], held: dict[str, Any]) -> bool:
    return any(r in held for r in refs)


def agree(measured: list[dict[str, Any]]) -> bool:
    """Do at least two measurements of the same quantity, from different sets, agree? Within
    twice their joint standard deviation, or within 5 % when none is given."""
    for i, a in enumerate(measured):
        for b in measured[i + 1 :]:
            if a["what"] != b["what"] or a["unit"] != b["unit"] or a["set"] == b["set"]:
                continue
            sd = ((a["sd"] or 0) ** 2 + (b["sd"] or 0) ** 2) ** 0.5
            room = 2 * sd if a["sd"] and b["sd"] else 0.05 * max(abs(a["value"]), abs(b["value"]))
            if abs(a["value"] - b["value"]) <= room:
                return True
    return False
