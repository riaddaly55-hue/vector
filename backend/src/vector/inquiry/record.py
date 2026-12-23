"""An investigation: question, sources, model, runs, checks, failures, in the order of the
workflow. The state is plain JSON; every change goes through a function that keeps the rules."""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from typing import Any

from vector.inquiry import evidence

STAGES = (
    "idea",
    "research",
    "formalization",
    "model",
    "simulation",
    "analysis",
    "validation",
    "documentation",
)
KINDS = ("paper", "textbook", "datasheet", "standard", "dataset", "benchmark", "manufacturer",
         "note")  # fmt: skip
MOST = 400  # entries, runs, sources, checks, measurements or failures of one investigation


class RecordError(ValueError):
    pass


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def new(title: str, question: str) -> dict[str, Any]:
    state: dict[str, Any] = {
        "title": title.strip(), "question": question.strip(), "stage": "idea", "status": "open",
        "entries": [], "runs": [], "sources": [], "checks": [], "measurements": [], "failures": [],
        "waived": {}, "created_at": _now(),
    }  # fmt: skip
    if not state["title"] or not state["question"]:
        raise RecordError("an investigation needs a title and a question")
    return state


def _put(state: dict[str, Any], what: str, letter: str, item: dict[str, Any]) -> dict[str, Any]:
    if len(state[what]) >= MOST:
        raise RecordError(f"an investigation holds at most {MOST} {what}")
    item = {"id": f"{letter}{len(state[what]) + 1}", "at": _now(), **item}
    state[what].append(item)
    return item


def _find(state: dict[str, Any], what: str, key: str) -> dict[str, Any]:
    for x in state[what]:
        if x["id"] == key:
            found: dict[str, Any] = x
            return found
    raise RecordError(f"{key[:20]!r} is not in the {what} of this investigation")


def reach(state: dict[str, Any], stage: str, waive: str = "") -> None:
    """Go on to a stage. A stage without any content before it is only passed with a reason."""
    if stage not in STAGES:
        raise RecordError(f"no stage {stage[:30]!r}; use one of {', '.join(STAGES)}")
    # the question is the idea
    done = {"idea"} | {e["stage"] for e in state["entries"]} | set(state["waived"])
    for before in STAGES[: STAGES.index(stage)]:
        if before not in done:
            if not waive.strip():
                raise RecordError(
                    f"the stage {before} is empty: fill it, or say why it is left out"
                )
            state["waived"][before] = waive.strip()[:500]
    if STAGES.index(stage) > STAGES.index(state["stage"]):
        state["stage"] = stage


def add(
    state: dict[str, Any],
    stage: str,
    label: str,
    text: str,
    *,
    sources: list[str] | None = None,
    refs: list[str] | None = None,
    because: str = "",
    waive: str = "",
    by: str = "user:owner",
) -> dict[str, Any]:
    if not text.strip():
        raise RecordError("an entry needs a text")
    for s in sources or []:
        _find(state, "sources", s)
    entry = {
        "stage": stage,
        "label": label,
        "text": text.strip()[:4000],
        "sources": sources or [],
        "refs": refs or [],
        "because": because.strip()[:1000],
        "by": by,
    }
    evidence.allow(label, entry, state)
    if stage == "documentation" and open_failures(state):
        raise RecordError(
            "a failure is still open: say why it failed, what was changed, and run it again"
        )
    reach(state, stage, waive)
    if stage == "documentation":
        state["status"] = "documented"
    return _put(state, "entries", "E", entry)


def cite(state: dict[str, Any], source: dict[str, Any]) -> dict[str, Any]:
    """Take a source of the library into the investigation (a copy: later changes do not alter
    what was used)."""
    for s in state["sources"]:
        if s["key"] == source["key"]:
            return dict(s)
    keep = {k: source.get(k, "") for k in ("key", "kind", "title", "ref", "by", "read", "note")}
    return _put(state, "sources", "S", keep)


def run(state: dict[str, Any], item: dict[str, Any], retests: str = "") -> dict[str, Any]:
    """Keep a run. A refused or crashed run opens a failure; a run that retests a failure closes
    it only when it worked and the failure was explained and repaired."""
    fault = _find(state, "failures", retests) if retests else None
    if fault is not None and not fault["change"]:
        raise RecordError(f"{retests} needs a reason and a change before the retest")
    if fault is not None:
        old = _find(state, "runs", fault["run"])
        for seen in _failed_runs(state, fault):
            if _unchanged(seen, item):
                raise RecordError(f"nothing was changed since {seen['id']}: the same run again "
                                  "repairs nothing")  # fmt: skip
        if item["ok"]:
            _related(state, fault, old, item)
    kept = _put(state, "runs", "R", {**item, "retests": retests})
    if not kept["ok"]:
        # a check that was not met before stays to be met
        _put(state, "failures", "F", {"run": kept["id"], "check": fault["check"] if fault else "",
             "what": kept["error"], "why": "", "change": "", "retest": "", "after":
             fault["id"] if fault else "", "status": "failed"})  # fmt: skip
        if fault is not None:
            fault["retest"], fault["status"] = kept["id"], "failed again"
    elif fault is not None:
        fault["retest"] = kept["id"]
        # a failed check is closed by the next check, a failed run by a run that works
        fault["status"] = "retested" if not fault["check"] else "to be checked"
    return kept


def _failed_runs(state: dict[str, Any], fault: dict[str, Any]) -> list[dict[str, Any]]:
    """The runs that failed before this one, back to the first."""
    out: list[dict[str, Any]] = []
    now: dict[str, Any] | None = fault
    while now is not None:
        out.append(_find(state, "runs", now["run"]))
        if now["check"]:
            out.append(_find(state, "runs", _find(state, "checks", now["check"])["run"]))
        now = _find(state, "failures", now["after"]) if now.get("after") else None
    return out


def _unchanged(old: dict[str, Any], new: dict[str, Any]) -> bool:
    if old["tool"] != new["tool"] or old.get("equations") != new.get("equations"):
        return False
    if old["ok"] and new["ok"]:
        return bool(old.get("outputs") == new.get("outputs"))
    return bool(old.get("settings") == new.get("settings"))


_LEFT = re.compile(r"^\s*(?:d(\w+)\s*/\s*dt|(\w+))\s*'?\s*=", re.M)


def names(equations: str) -> set[str]:
    """What a model written as equations calculates or is given."""
    return {a or b for a, b in _LEFT.findall(equations.replace(";", "\n"))}


def _related(state: dict[str, Any], fault: dict[str, Any], old: dict[str, Any],
             new: dict[str, Any]) -> None:  # fmt: skip
    """A retest calculates the same thing again; another model that works repairs nothing."""
    had, has = names(old.get("equations", "")), names(new.get("equations", ""))
    if had:
        if 2 * len(had & has) < len(had):
            raise RecordError(f"this run is of another model: it has too little in common with "
                              f"{old['id']} ({', '.join(sorted(had - has)[:6])} are missing)"
                              )  # fmt: skip
    elif old["tool"] != new["tool"]:
        raise RecordError(f"{old['id']} was {old['tool']}: run that again, not {new['tool']}")
    if fault["check"]:
        wanted = _find(state, "checks", fault["check"])["output"]
        if wanted not in new.get("outputs", {}):
            raise RecordError(f"this run has no {wanted[:60]}, which missed its reference")


def analyse(state: dict[str, Any], failure: str, why: str) -> dict[str, Any]:
    fault = _find(state, "failures", failure)
    if not why.strip():
        raise RecordError("say why it failed")
    fault["why"], fault["status"] = why.strip()[:2000], "analyzed"
    return fault


def repair(state: dict[str, Any], failure: str, change: str) -> dict[str, Any]:
    fault = _find(state, "failures", failure)
    if not fault["why"]:
        raise RecordError("say first why it failed, then what was changed")
    if not change.strip():
        raise RecordError("say what was changed")
    fault["change"], fault["status"] = change.strip()[:2000], "repaired"
    return fault


def correct(state: dict[str, Any], failure: str, reference: float, why: str,
            by: str = "user:owner") -> dict[str, Any]:  # fmt: skip
    """The reference was written down wrongly, the model stays as it is. Both values are kept,
    and agreement with the corrected one is no independent check."""
    fault = _find(state, "failures", failure)
    if not by.startswith("user:"):
        raise RecordError("only the owner corrects a reference")
    if not why.strip():
        raise RecordError("say what was wrong with the reference")
    if not fault["check"] or fault["status"] in ("retested", "failed again"):
        raise RecordError(f"{failure} is no open check against a reference")
    old = _find(state, "checks", fault["check"])
    if old["against"].startswith("M"):
        raise RecordError("a measurement is not corrected: enter the new one")
    if _near(old["reference"], reference):
        raise RecordError("this is the same reference")
    kept = check(state, old["run"], old["output"], reference, old["tolerance_pct"], old["against"],
                 f"reference corrected from {old['reference']:.6g}", by)  # fmt: skip
    kept["corrected"] = old.get("corrected", old["reference"])
    fault["why"] = fault["why"] or why.strip()[:2000]
    fault["change"] = f"reference corrected from {old['reference']:.6g} to {reference:.6g}: {why}"[
        :2000
    ]
    fault["retest"] = old["run"]
    fault["status"] = "retested" if kept["passed"] else "failed again"
    return kept


def open_failures(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Failures that were not repaired and run again. One that failed again is followed by its
    own successor."""
    return [f for f in state["failures"] if f["status"] not in ("retested", "failed again")]


def measure(state: dict[str, Any], what: str, value: float, unit: str, how: str, *,
            sd: float | None = None, dataset: str = "") -> dict[str, Any]:  # fmt: skip
    """A measurement of the owner. No tool that a model can call leads here."""
    if not what.strip() or not how.strip():
        raise RecordError("a measurement needs what was measured and how")
    if not math.isfinite(value) or (sd is not None and not (math.isfinite(sd) and sd >= 0)):
        raise RecordError("the value and its standard deviation must be finite")
    return _put(state, "measurements", "M", {
        "what": what.strip()[:200], "value": value, "unit": unit.strip()[:40], "sd": sd,
        "how": how.strip()[:1000], "set": dataset.strip()[:200]
        or f"set {len(state['measurements']) + 1}",
    })  # fmt: skip


def check(state: dict[str, Any], run_id: str, output: str, reference: float, tolerance_pct: float,
          against: str, note: str = "", by: str = "user:owner") -> dict[str, Any]:  # fmt: skip
    """Compare a number of a run with a reference (a source S… or a measurement M…)."""
    r = _find(state, "runs", run_id)
    held = r.get("outputs", {})
    if not r["ok"] or output not in held:
        raise RecordError(f"{run_id} has no output {output[:60]!r}")
    if _put_in(r, output):
        raise RecordError(f"{output[:60]} is a number that was put into the model, not one "
                          "that it calculated: a check of it says nothing. If a plain number in "
                          "its formula is a quantity of its own, give it a name on its own line, "
                          "for example R = 10 and I = V/R")  # fmt: skip
    what = "measurements" if against.startswith("M") else "sources"
    base = _find(state, what, against)
    if what == "measurements" and not by.startswith("user:"):
        raise RecordError("only the owner compares with the owner's measurements")
    if what == "measurements":
        reference = base["value"]
    if not math.isfinite(reference) or not 0 < tolerance_pct <= 100:
        raise RecordError("a check needs a finite reference and a tolerance of 0 to 100 %")
    value = float(held[output])
    off = value - reference
    room = tolerance_pct / 100 * abs(reference)
    fault = next((f for f in state["failures"] if f["retest"] == run_id and f["check"]
                  and f["status"] == "to be checked"
                  and _same(_find(state, "checks", f["check"]), output, reference, tolerance_pct)),
                 None)  # fmt: skip
    kept = _put(state, "checks", "C", {
        "run": run_id, "output": output, "value": value, "reference": reference, "against": against,
        "absolute": off, "relative": off / abs(reference) if reference else None,
        "tolerance_pct": tolerance_pct, "passed": abs(off) <= room, "note": note.strip()[:1000],
        "by": by, "kind": "experiment" if what == "measurements" else base["kind"],
        "fitted": _aimed(state, r, output, reference),
    })  # fmt: skip
    root = _root(r, output)[0]
    for c in state["checks"][:-1]:  # the correction of a reference stays with the value
        there = _find(state, "runs", c["run"])
        if "corrected" in c and (root == _root(there, c["output"])[0] or _tens(value, c["value"])):
            kept["corrected"] = c["corrected"]
    if not kept["passed"]:
        _put(state, "failures", "F", {
            "run": run_id, "check": kept["id"], "why": "", "change": "", "retest": "",
            "what": f"{output} is {value:.6g}, the reference {reference:.6g}", "status": "failed",
        })  # fmt: skip
        if fault is not None:
            fault["status"] = "failed again"
    elif fault is not None:
        fault["status"] = "retested"
    return kept


def _root(run: dict[str, Any], output: str) -> tuple[str, float]:
    """The value of which this output is only a multiple, and the factor."""
    name, _, end = output.partition(".")
    far, times = run.get("roots", {}).get(name, (name, 1.0))
    if times < 0:
        end = {"most": "least", "least": "most"}.get(end, end)
    return (f"{far}.{end}" if end else far), float(times)


def _aimed(state: dict[str, Any], run: dict[str, Any], output: str, reference: float) -> bool:
    """Was the model changed to give this value? It is so when an earlier check of the same thing
    failed (under this name, another name, or in another unit) and the result now lies where that
    check wanted it. The number decides too: a value may come back under a new name."""
    root, times = _root(run, output)
    value = float(run["outputs"][output])
    for c in state["checks"]:
        if c["passed"]:
            continue
        old, scale = _root(_find(state, "runs", c["run"]), c["output"])
        there = run["outputs"].get(c["output"])
        if root == old:
            unit = scale / times
        elif there is not None and _near(float(there), value):
            unit = 1.0
        else:
            unit = next((u for u in (1.0, 1e3, 1e-3, 1e6, 1e-6)
                         if abs(value * u - c["reference"])
                         <= c["tolerance_pct"] / 100 * abs(c["reference"])), 0.0)  # fmt: skip
        room = c["tolerance_pct"] / 100 * abs(c["reference"])
        if min(abs(x * unit - c["reference"]) for x in (value, reference)) <= room:
            return True
    return False


def _near(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-9)


def _tens(a: float, b: float) -> bool:
    """The same number up to a power of ten."""
    if not a or not b or a * b < 0:
        return False
    tens = math.log10(a / b)
    return abs(tens - round(tens)) < 1e-9


#: inch, foot, yard, mile, pound, pound-force, psi, hour, minute, km/h, degree, turn, rpm, g, cal
UNITS = (0.0254, 0.3048, 0.9144, 1609.344, 0.45359237, 4.4482216, 6894.757, 3600.0, 60.0, 3.6,
         math.pi / 180, 2 * math.pi, math.pi / 30, 9.80665, 4.184)  # fmt: skip


def _unit(times: float) -> bool:
    """Only a change of unit, not a calculation?"""
    for u in (1.0, *UNITS):
        for x in (abs(times) * u, abs(times) / u):
            tens = math.log10(x)
            if abs(tens - round(tens)) < 1e-5:
                return True
    return False


def _same(failed: dict[str, Any], output: str, reference: float, tolerance_pct: float) -> bool:
    """Only the same comparison, at least as strict, closes a failed one."""
    return (failed["output"] == output and _near(failed["reference"], reference)
            and tolerance_pct <= failed["tolerance_pct"] * (1 + 1e-9))  # fmt: skip


def _put_in(run: dict[str, Any], output: str) -> bool:
    """Is this output only an input handed back, under its own or another name or unit?

    Decided by how the output is made and not by its number: a result may well be equal to
    something that was given."""
    given = run.get("given", [])
    if output in given or output.startswith("values."):
        return True
    value = float(run["outputs"][output])
    root, times = _root(run, output)
    if root in given:
        return _unit(times)
    name, _, end = root.partition(".")
    if end in ("most", "least") and name in run.get("starts", {}):
        return _near(float(run["starts"][name]) * times, value)  # never went beyond its start
    if run.get("equations"):
        return False
    # another tool: the same name and the same number
    last = output.rsplit(".", 1)[-1]
    named = [d[last] for d in (run.get("settings", {}), run.get("defaults", {})) if last in d]
    return any(isinstance(x, (int, float)) and _near(float(x), value) for x in named)


def standing(state: dict[str, Any]) -> str:
    """The most that can be said about the model of this investigation, in one phrase."""
    if open_failures(state):
        return "failed, not repaired yet"
    near = [c for c in state["checks"] if c["passed"]]
    passed = [c for c in near if evidence.confirmed(c)]
    if any(c["kind"] == "experiment" for c in passed):
        return "checked against a measurement"
    if any(c["kind"] == "dataset" for c in passed):
        return "checked against published measurements"
    if passed:
        return "checked against a published value"
    if any(evidence.owner(c) and "corrected" in c for c in near):
        return "agrees with a reference that was corrected after the check failed"
    if any(evidence.owner(c) and c.get("fitted") for c in near):
        return "agrees after a repair that aimed at this value, not checked independently"
    if any(evidence.owner(c) for c in near):
        return "compared only roughly"
    if near:
        return "compared with a value the owner has not confirmed"
    if any(r["ok"] for r in state["runs"]):
        return "simulated only, not checked"
    return "nothing calculated yet"
