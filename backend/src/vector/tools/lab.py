"""The virtual laboratory (Directive #8, docs/lab.md): experiments on any of VECTOR's
calculations or on a model written as equations, and investigations that keep what was done.

* ``lab.model``, ``lab.study``, ``lab.benchmarks``, ``lab.fields``, ``lab.records`` read and
  calculate only (R0). A study asks for its first run through the tool service, so Guardian
  decides the target tool; the other runs of the same tool use its handler directly.
* ``lab.investigate`` and ``lab.record`` write to the local database (R1).
* A measurement is no tool: only the owner enters one, through ``POST /lab/measurements``
  (``api.lab``), so nothing a model says can become an experimental result.
"""

from __future__ import annotations

import asyncio
import copy
import importlib.util
import json
import math
import time
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints, ValidationError, model_validator

from vector.inquiry import benchmarks, cost, coverage, evidence, record, report
from vector.inquiry.store import LabStore
from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError

READ, WRITE = "lab.compute", "lab.write"
#: calculations without files, network or processes: runs after the first use the handler
DIRECT = (
    "actuator.",
    "robot.",
    "sensor.",
    "headset.",
    "light.",
    "protect.",
    "testlab.",
    "system.",
    "flight.",
)
#: calculations that may start a process or are kept in the database: each run is its own call
THROUGH = {"forge.fea", "forge.multibody", "science.simulate_ode", "science.simulate_structural",
           "science.simulate_thermal", "earth.energy_balance"}  # fmt: skip
MOST_THROUGH = 36
Num = Annotated[float, Field(allow_inf_nan=False)]
Path = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=2000)]
_ONE = asyncio.Semaphore(1)  # one study at a time: each uses a processor fully


class LabOut(Out):
    tool: str
    data: dict[str, Any]
    text: str


SECONDS = {"ms": 1e-3, "min": 60.0, "h": 3600.0, "day": 86400.0}
UNIT = {"ms": "millisecond", "min": "minute", "h": "hour", "day": "day"}


class ModelArgs(Args):
    model: str = Field(min_length=3, max_length=8000, description="equations, one on each line: "
                       "'name = expression', 'dx/dt = expression', 'x(0) = value'")  # fmt: skip
    end: Num = Field(default=10, gt=0, le=1e9, description="end time, when there are rates")
    unit: Literal["ms", "min", "h", "day"] | None = Field(
        default=None,
        description="unit in which the end time was given, when it is not known whether the "
        "rates are written for it or for seconds: both are then calculated",
    )
    points: int = Field(default=300, ge=20, le=2000)
    values: dict[Path, Num] = Field(default_factory=dict, max_length=60,
                                    description="other values for given names")  # fmt: skip


class FactorIn(Args):
    name: Path = Field(description="name of a given value of the model, or path of an argument "
                       "of the tool, as 'load_nm' or 'loads.0.1'")  # fmt: skip
    low: Num
    high: Num
    log: bool = False
    normal: bool = Field(
        default=False, description="scatter, sensitivity: 95 % lie between low and high"
    )

    @model_validator(mode="after")
    def _order(self) -> FactorIn:
        if not self.low < self.high:
            raise ValueError("low must be below high")
        if self.log and self.low <= 0:
            raise ValueError("a logarithmic range must be above zero")
        return self


class OutputIn(Args):
    name: Path = Field(description="name of a number in the result")
    least: Num | None = None
    most: Num | None = None


class Target(Args):
    model: str = Field(default="", max_length=8000)
    end: Num = Field(default=10, gt=0, le=1e9)
    tool: Annotated[str, StringConstraints(pattern=r"^[a-z_]+\.[a-z0-9_]+$")] | None = None
    args: dict[str, Any] = Field(default_factory=dict, max_length=60)

    @model_validator(mode="after")
    def _one(self) -> Target:
        if bool(self.model.strip()) == bool(self.tool):
            raise ValueError("give either a model as equations or a tool")
        return self


Kind = Literal["sweep", "map", "sensitivity", "scatter", "best", "limits", "reduced"]


class StudyArgs(Target):
    kind: Kind = "sweep"
    factors: list[FactorIn] = Field(min_length=1, max_length=8)
    outputs: list[OutputIn] = Field(min_length=1, max_length=6)
    goal: Literal["least", "most", "target"] = "least"
    target: Num = 0.0
    runs: int | None = Field(default=None, ge=5, le=20000)
    seconds: Num = Field(default=60, ge=5, le=240, description="time allowed for the runs")
    seed: int = Field(default=1, ge=0, le=9999)

    @model_validator(mode="after")
    def _names(self) -> StudyArgs:
        for what in (self.factors, self.outputs):
            if len({x.name for x in what}) < len(what):
                raise ValueError("each factor and output may be named once")
        limited = any(o.least is not None or o.most is not None for o in self.outputs)
        if self.kind == "limits" and not limited:
            raise ValueError("a limit study needs a least or most value of an output")
        return self


class ColumnIn(Args):
    column: Path = Field(description="heading of the table")
    name: Path = Field(description="given value of the model or argument of the tool; 't' for "
                       "the time; '-' to leave it out; for the measured result: name of the "
                       "calculated one")  # fmt: skip
    unit: str = Field(default="", max_length=24, description="unit of the column, when the "
                      "heading has none")  # fmt: skip


class FitIn(Args):
    name: Path = Field(description="value to find")
    low: Num | None = Field(default=None, description="none: a hundredth of today's value")
    high: Num | None = None


class CompareArgs(Target):
    csv: str = Field(default="", max_length=200_000,
                     description="measured table as CSV text with one row of headings and units; "
                     "empty: a published example")  # fmt: skip
    columns: list[ColumnIn] = Field(
        default_factory=list,
        max_length=12,
        description="what the columns are; none: found by their headings",
    )
    output: str = Field(default="", max_length=120,
                        description="calculated result the test measured; none: found by the "
                        "headings")  # fmt: skip
    fit: list[FitIn] = Field(default_factory=list, max_length=4,
                             description="values to find from the results")  # fmt: skip
    sd: Num | None = Field(default=None, gt=0, description="standard deviation of one "
                           "measurement, in the unit of its column")  # fmt: skip
    limit_pct: Num | None = Field(default=None, gt=0, le=1000,
                                  description="difference allowed, %")  # fmt: skip
    seconds: Num = Field(default=60, ge=5, le=240, description="time allowed for the runs")

    @model_validator(mode="before")
    @classmethod
    def _example(cls, x: Any) -> Any:
        if isinstance(x, dict) and not str(x.get("csv") or "").strip():
            if x.get("model") or x.get("tool"):
                return x  # refused with words when it runs
            from vector.tools.lab_compare import EXAMPLE

            return {**x, **EXAMPLE}
        return x


class BenchArgs(Args):
    field: str = Field(default="", max_length=60)
    slow: bool = Field(default=True, description="also the cases that take longer")


class NoArgs(Args):
    pass


class RecordsArgs(Args):
    id: str = Field(default="", max_length=40)
    sources: bool = False
    find: str = Field(default="", max_length=200)
    kind: str = Field(default="", max_length=20)


class Reference(Args):
    output: Path
    value: Num
    tolerance_pct: Num = Field(default=5, gt=0, le=100)
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=400)]
    ref: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=500)]
    kind: Literal["paper", "textbook", "datasheet", "standard", "dataset", "benchmark",
                  "manufacturer", "note"] = "textbook"  # fmt: skip


class InvestigateArgs(Target):
    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=5, max_length=2000)
    ]
    title: str = Field(default="", max_length=200)
    factors: list[FactorIn] = Field(default_factory=list, max_length=8)
    outputs: list[OutputIn] = Field(default_factory=list, max_length=6)
    kind: Kind | None = None
    goal: Literal["least", "most", "target"] = "least"
    target: Num = 0.0
    seconds: Num = Field(default=60, ge=5, le=120)
    literature: bool = Field(
        default=False,
        description="search published work first (sends the question over the network)",
    )
    reference: Reference | None = None

    @model_validator(mode="after")
    def _study(self) -> InvestigateArgs:
        if self.factors and not self.outputs:
            raise ValueError("name the outputs the experiment looks at")
        return self


class RecordArgs(Args):
    id: str = Field(default="", max_length=40)
    action: Literal["create", "source", "cite", "entry", "run", "analyze", "repair", "correct",
                    "check"]  # fmt: skip
    title: str = Field(default="", max_length=400)
    question: Text = ""
    # source
    kind: str = Field(default="", max_length=20)
    ref: str = Field(default="", max_length=500)
    read: bool = False
    note: str = Field(default="", max_length=1000)
    source: str = Field(default="", max_length=60)
    # entry
    stage: str = Field(default="", max_length=20)
    label: str = Field(default="", max_length=20)
    text: Text = ""
    because: str = Field(default="", max_length=1000)
    sources: list[str] = Field(default_factory=list, max_length=30)
    refs: list[str] = Field(default_factory=list, max_length=30)
    waive: str = Field(default="", max_length=500)
    # run, failure, check
    execution: str = Field(default="", max_length=80)
    failure: str = Field(default="", max_length=10)
    run: str = Field(default="", max_length=10)
    output: str = Field(default="", max_length=120)
    reference: Num = 0.0
    tolerance_pct: Num = Field(default=5, gt=0, le=100)
    against: str = Field(default="", max_length=10)


# ---- numbers in and out of any tool ----------------------------------------------------------


def flat(x: Any, most: int = 200) -> dict[str, float]:
    """Numbers of a result by path, those near the top first; long lists (curves) are left out."""
    out: dict[str, float] = {}
    level: list[tuple[str, Any]] = [("", x)]
    for _ in range(6):
        below: list[tuple[str, Any]] = []
        for path, v in level:
            if isinstance(v, bool) or v is None:
                continue
            if isinstance(v, (int, float)):
                if path and math.isfinite(v) and len(out) < most:
                    out[path] = float(v)
            elif isinstance(v, dict):
                below += [(f"{path}.{k}" if path else str(k), w) for k, w in v.items()]
            elif isinstance(v, (list, tuple)) and len(v) <= 12:
                below += [(f"{path}.{i}", w) for i, w in enumerate(v)]
        level = below[:2000]
    return out


def _dig(x: Any, path: str) -> float | None:
    """The number at a path, also when a name holds a point."""
    if not path:
        ok = isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
        return float(x) if ok else None
    if isinstance(x, dict):
        for k, v in x.items():
            if path == k or path.startswith(f"{k}."):
                got = _dig(v, path[len(k) + 1 :])
                if got is not None:
                    return got
    elif isinstance(x, (list, tuple)):
        head, _, rest = path.partition(".")
        if head.isdigit() and int(head) < len(x):
            return _dig(x[int(head)], rest)
    return None


def _put(args: dict[str, Any], path: str, value: float) -> None:
    """Set an argument by path. The place must exist, except for a plain name."""
    *way, last = path.split(".")
    x: Any = args
    for k in way:
        x = x[int(k)] if isinstance(x, list) else x[k]
    if isinstance(x, list):
        if not 0 <= int(last) < len(x):
            raise IndexError(last)
        x[int(last)] = value
    else:
        x[last] = value


def _get(args: Any, path: str) -> Any:
    x = args
    for k in path.split("."):
        x = x[int(k)] if isinstance(x, list) else x[k]
    return x


def _body(out: dict[str, Any]) -> Any:
    """The part of a tool output that holds its numbers."""
    for key in ("data", "result"):
        if isinstance(out.get(key), dict):
            return out[key]
    return out


UNSURE = ("the course found does not agree with its own equations, so the solver passed over "
          "something short or too steep; take another time, or make sudden "
          "things more gradual")  # fmt: skip
LATE = "the runs take much longer than the first one did: allow more time or ask for fewer runs"


class Rig:
    """One target with numbers in and numbers out."""

    def __init__(self, a: Target, ctx: ToolContext) -> None:
        self.a, self.ctx = a, ctx
        self.refused: dict[str, int] = {}
        self.last: Any = None
        self.text = ""
        self.whole: set[str] = set()
        self.model: Any = None
        self.tool: Any = None
        if a.tool is None:
            from vector.inquiry.formula import Model

            self.model = Model(a.model)
            # shares and spreads need less accuracy than a best value
            self.rtol = 1e-7 if getattr(a, "kind", "") in ("sensitivity", "scatter") else 1e-8
            #: only these need their largest and smallest value
            self.peaks = {n.rsplit(".", 1)[0] for o in getattr(a, "outputs", [])
                          if (n := o.name).endswith((".most", ".least"))}  # fmt: skip
            return
        if not (a.tool.startswith(DIRECT) or a.tool in THROUGH):
            raise ToolError("invalid_params", f"{a.tool} is no calculation that can be repeated "
                            "here; use one of " + ", ".join(x + "*" for x in DIRECT) + ", "
                            + ", ".join(sorted(THROUGH)))  # fmt: skip
        self.tool = _service(ctx).tools.registry.get(a.tool)
        d = self.tool.definition
        if d.risk != 0 or d.side_effect != "none":
            raise ToolError("invalid_params", f"{a.tool} does more than calculate")
        # whole numbers stay whole
        for name, f in self.tool.input_model.model_fields.items():
            if f.annotation is int:
                self.whole.add(name)

    @property
    def direct(self) -> bool:
        return self.tool is None or self.tool.definition.id.startswith(DIRECT)

    def base(self) -> dict[str, float]:
        """The numbers that can be changed, with today's values."""
        if self.model is not None:
            return dict(self.model.given())
        full = {
            k: f.default
            for k, f in self.tool.input_model.model_fields.items()
            if isinstance(f.default, (int, float)) and not isinstance(f.default, bool)
        }
        return flat({**full, **self.a.args})

    def args(self, change: dict[str, float]) -> dict[str, Any]:
        args = copy.deepcopy(self.a.args)
        for k, v in change.items():
            try:
                _put(args, k, round(v) if k in self.whole else v)
            except (KeyError, IndexError, ValueError, TypeError) as exc:
                raise ToolError("invalid_params", f"there is no argument {k[:80]!r}") from exc
        return args

    async def pilot(self, change: dict[str, float]) -> tuple[Any, float]:
        """The first run: through the tool service, so Guardian decides it."""
        start = time.monotonic()
        if self.model is not None:
            out: Any = await asyncio.to_thread(self._solve, change, 60.0)
        else:
            rec = await _call(self.ctx, self.tool.definition.id, self.args(change))
            whole = rec.result["output"]
            self.text, out = str(whole.get("text", "")), _body(whole)
        self.last = out
        return out, time.monotonic() - start

    def _solve(self, change: dict[str, float], seconds: float) -> Any:
        from vector.kernel import budget

        with budget.limit(seconds, self.ctx.cancel.is_set):
            r = self.model.run(change, self.a.end, 2, self.rtol, self.peaks)
        if not r.get("sure", True):
            from vector.inquiry.formula import FormulaError

            raise FormulaError(UNSURE)
        return solved(r)

    async def many(self, rows: list[dict[str, float]], outs: list[str], ends: float,
                   told: Callable[[int], None]) -> list[list[float] | None]:  # fmt: skip
        got: list[list[float] | None] = []
        if self.model is not None:

            def work() -> None:
                from vector.inquiry.formula import FormulaError

                for x in rows:
                    left = ends - time.monotonic()
                    if self.ctx.cancel.is_set():
                        raise ToolError("cancelled", "the study was cancelled")
                    if left <= 0:
                        raise ToolError("timeout", LATE)
                    try:
                        got.append(self.pick(self._solve(x, max(left, 0.01)), outs))
                    except FormulaError as exc:
                        self.refuse(str(exc))
                        got.append(None)
                    told(1)

            await asyncio.to_thread(work)
            return got
        for x in rows:
            if self.ctx.cancel.is_set():
                raise ToolError("cancelled", "the study was cancelled")
            if time.monotonic() > ends:
                raise ToolError("timeout", LATE)
            try:
                got.append(self.pick(await self._one(x), outs))
            except ToolError as exc:
                if exc.code in ("cancelled", "nesting_limit", "unavailable", "not_allowed"):
                    raise
                self.refuse(exc.message)
                got.append(None)
            except ValidationError as exc:
                first = exc.errors(include_url=False, include_input=False)[0]
                self.refuse(f"{'.'.join(map(str, first['loc']))}: {first['msg']}")
                got.append(None)
            told(1)
        return got

    async def _one(self, x: dict[str, float]) -> Any:
        args = self.args(x)
        if not self.direct:
            rec = await _call(self.ctx, self.tool.definition.id, args)
            return _body(rec.result["output"])
        parsed = self.tool.input_model.model_validate(args)
        for _ in range(40):
            try:
                out = await self.tool.handler(parsed, self.ctx)
            except ToolError as exc:
                if exc.code != "busy":
                    raise
                await asyncio.sleep(0.25)
            else:
                return _body(out.model_dump())
        raise ToolError("busy", "other calculations are running; try again")

    def pick(self, out: Any, outs: list[str]) -> list[float] | None:
        row = [_dig(out, k) for k in outs]
        if any(v is None for v in row):
            lost = [k for k, v in zip(outs, row, strict=True) if v is None]
            self.refuse("no value for " + ", ".join(lost))
            return None
        return [float(v) for v in row if v is not None]

    def refuse(self, why: str) -> None:
        why = why[:200]
        if why in self.refused or len(self.refused) < 20:
            self.refused[why] = self.refused.get(why, 0) + 1


def solved(r: dict[str, Any]) -> dict[str, Any]:
    """Numbers of a model run by name: value or end value, and ``name.most``, ``name.least``."""
    out: dict[str, Any] = dict(r["values"])
    for k, v in r.get("final", {}).items():
        out[k] = v
        if k in r["most"]:
            out[f"{k}.most"], out[f"{k}.least"] = r["most"][k], r["least"][k]
    return out


class Lab:
    """What the laboratory needs from the application; ``tools`` is set after the service."""

    def __init__(self, db: Any) -> None:
        self.store = LabStore(db)
        self.tools: Any = None


def _service(ctx: ToolContext) -> Lab:
    if ctx.lab is None or ctx.lab.tools is None:
        raise ToolError("unavailable", "the laboratory is not configured", status=503)
    lab: Lab = ctx.lab
    return lab


async def _call(ctx: ToolContext, tool: str, args: dict[str, Any], keep: bool = False) -> Any:
    """A tool call inside this one, decided by Guardian like any other."""
    rec = await _service(ctx).tools.submit(
        tool, args, actor=ctx.actor, origin={"lab": ctx.execution_id}, within=ctx.execution_id
    )
    if rec.status == "awaiting_approval":  # this call goes on without it
        _service(ctx).tools.withdraw(rec.id, "the investigation went on without it")
    if rec.status != "completed" and not keep:
        why = (rec.error or {}).get("message") or rec.status.replace("_", " ")
        code = (rec.error or {}).get("code") or "not_allowed"
        raise ToolError(code, f"{tool}: {why}")
    return rec


def _say(x: Any) -> str:
    if not isinstance(x, float):
        return str(x)
    return f"{0.0 if abs(x) < 1e-300 else x:.4g}"


def _pairs(x: dict[str, Any], most: int = 8) -> str:
    return ", ".join(f"{k} = {_say(v)}" for k, v in list(x.items())[:most])


# ---- the tools -------------------------------------------------------------------------------


async def _model(a: ModelArgs, ctx: ToolContext) -> LabOut:
    from vector.inquiry.formula import MEANING, Model

    def work() -> tuple[Any, dict[str, Any]]:
        from vector.kernel import budget

        m = Model(a.model)
        with budget.limit(50, ctx.cancel.is_set):
            r = m.run(dict(a.values), a.end, a.points)
            if m.rates:  # the same with a hundredfold coarser tolerance: do the numbers stand?
                try:
                    rough = m.run(dict(a.values), a.end, 20, 1e-7)
                    r["steady"] = max(
                        abs(rough["final"][k] - x)
                        / (max(abs(r["most"][k]), abs(r["least"][k])) or 1)
                        for k, x in r["final"].items()
                    )
                except (ValueError, TimeoutError):
                    r["steady"] = None
            return m, r

    m, r = await asyncio.to_thread(work)
    other = None
    if a.unit and m.rates:
        # the same time in seconds, for rates written in SI units
        seconds = a.end * SECONDS[a.unit]
        try:
            b = await asyncio.to_thread(
                lambda: m.run(dict(a.values), seconds, 20, peaks=set(m.rates)))  # fmt: skip
            other = {"end": seconds, "final": b["final"]}
        except (ValueError, TimeoutError) as exc:
            other = {"end": seconds, "final": None, "why": str(exc)[:200]}
    out = solved(r)
    shown = r.get("final") or {k: v for k, v in r["values"].items() if k not in m.given()}
    data = {**out, "values": {**m.given(), **a.values}, "units": m.units,
            "names": list(shown or r["values"]), "line": r.get("line"), "end": a.end,
            "constants": m.constants, "jumps": r.get("jumps"),
            "steady": r.get("steady"), "sure": r.get("sure", True),
            "unit": a.unit, "in_seconds": other,
            "starts": r.get("starts", {})}  # fmt: skip
    if m.rates and other:
        si = _pairs(other["final"]) if other["final"] else f"no result ({other['why']})"
        text = (
            f"Your equations do not say in which unit t counts, and it changes the result. If the "
            f"rates are per {UNIT[a.unit or 'ms']}, then after {a.end:g} {a.unit}: "
            f"{_pairs(shown)}. If they are per second (SI units), then after {other['end']:g} s: "
            f"{si}. The picture shows the first reading. "
        )
    elif m.rates:
        text = f"At the end of the course (t = {a.end:g}): {_pairs(shown)}. "
    if m.rates:
        first = next(iter(m.rates))
        text += f"{first} runs from {_say(r['least'][first])} to {_say(r['most'][first])}. "
    else:
        text = f"{_pairs(shown or r['values'], 12)}. "
    if m.constants:
        text += "Taken as known: " + ", ".join(
            f"{k} = {_say(x)} ({MEANING[k]})" for k, x in m.constants.items()) + ". "  # fmt: skip
    if m.rates and not r["sure"]:
        text += f"Do not rely on these numbers: {UNSURE}. "
    elif m.rates and (r.get("steady") is None or r["steady"] > 1e-3):
        text += ("The numbers at the end depend on the accuracy of the solution, so do not "
                 "trust them beyond that: the course is very sensitive, or has many very short "
                 "events. ")  # fmt: skip
    units = {k: u for k, u in m.units.items() if u}
    if units:
        text += "Units as you wrote them, not checked. "
    text += "Calculated from the equations given; whether they describe the real thing is open."
    return LabOut(tool="lab.model", data=data, text=text)


async def _study(a: StudyArgs, ctx: ToolContext) -> LabOut:
    from vector.inquiry import study

    rig = Rig(a, ctx)
    held = rig.base()
    names = [f.name for f in a.factors]
    lost = [n for n in names if n not in held and rig.model is not None]
    if lost:
        raise ToolError("invalid_params", f"{lost[0]!r} is no given value of the model; there are "
                        + ", ".join(list(held)[:20]))  # fmt: skip
    fs = [
        study.Factor(f.name, f.low, f.high, f.log, held.get(f.name), f.normal, f.name in rig.whole)
        for f in a.factors
    ]
    outs = [study.Output(o.name, o.least, o.most) for o in a.outputs]
    if a.kind not in ("scatter", "sensitivity") and any(f.normal for f in fs):
        raise ToolError("invalid_params", "a normal spread (normal) belongs to scatter and "
                        f"sensitivity; a {a.kind} study goes through the range evenly")  # fmt: skip
    try:
        await asyncio.wait_for(_ONE.acquire(), 10)
    except TimeoutError as exc:
        raise ToolError("busy", "another study is running: wait for it, or run this one in the "
                        "background") from exc  # fmt: skip
    try:
        try:
            first, seconds = await rig.pilot({f.name: f.middle for f in fs})
        except (ToolError, ValueError) as exc:
            # today's setting gives no answer; the ranges still may
            if a.kind == "limits" or getattr(exc, "code", "") in ("cancelled", "timeout"):
                raise
            first, seconds = await rig.pilot({f.name: f.at(0.5) for f in fs})
        now = rig.pick(first, [o.name for o in outs])
        if now is None:
            raise ToolError("invalid_params", next(iter(rig.refused)) + "; this result has "
                            + ", ".join(list(flat(first))[:40]))  # fmt: skip
        plan = cost.plan(a.kind, len(fs), a.runs, seconds / (1 if rig.direct else 1.0), a.seconds,
                         None if rig.direct else MOST_THROUGH)  # fmt: skip
        begin, done = time.monotonic(), 0
        ends = begin + min(2 * a.seconds, 280)

        def told(n: int) -> None:
            nonlocal done
            done += n

        gen = study.make(a.kind, fs, outs, plan["runs"], a.goal, a.target, a.seed)
        send: Any = None
        while True:
            try:
                batch = await asyncio.to_thread(_step, gen, send)
            except StopIteration as stop:
                result = stop.value
                break
            if batch is None:
                break
            if isinstance(batch, _Done):
                result = batch.value
                break
            rows = [dict(zip(names, map(float, x), strict=True)) for x in batch]
            send = await rig.many(rows, [o.name for o in outs], ends, told)
    finally:
        _ONE.release()
    took = time.monotonic() - begin
    result = _whole(result, rig.whole)
    data = {
        "kind": a.kind, "target": a.tool or "model", "factors": [f.model_dump() for f in a.factors],
        "outputs": [o.model_dump() for o in a.outputs], "result": result, "runs": done,
        "seconds": took, "plan": plan, "goal": a.goal, "aim": a.target,
        "refusals": [{"why": k, "count": v} for k, v in rig.refused.items()],
        "base": {o.name: v for o, v in zip(outs, now, strict=True)},
        "args": a.args, "model": a.model, "end": a.end,
        "starts": rig.model.begins() if rig.model is not None else {},
    }  # fmt: skip
    text = _tell(a, data) + (f"{plan['note']}. " if plan["note"] else "")
    if rig.refused:
        top = max(rig.refused, key=lambda k: rig.refused[k])
        text += f"{sum(rig.refused.values())} settings were refused, mostly: {top}. "
    text += f"{done} runs in {took:.3g} s. Simulated, not measured."
    return LabOut(tool="lab.study", data=json.loads(_json(data)), text=text)


async def _compare(a: CompareArgs, ctx: ToolContext) -> LabOut:
    from vector.tools.lab_compare import compare

    return await compare(a, ctx)


class _Done:
    def __init__(self, value: Any) -> None:
        self.value = value


def _step(gen: Any, send: Any) -> Any:
    """One step of a study in a thread (a StopIteration cannot leave a coroutine)."""
    try:
        return next(gen) if send is None else gen.send(send)
    except StopIteration as stop:
        return _Done(stop.value)


def _json(x: Any) -> str:
    """JSON without NaN or infinity: such a number becomes null."""

    def tidy(v: Any) -> Any:
        if hasattr(v, "tolist"):
            v = v.tolist()
        if isinstance(v, float):
            return v if math.isfinite(v) else None
        if isinstance(v, dict):
            return {str(k): tidy(w) for k, w in v.items()}
        if isinstance(v, (list, tuple)):
            return [tidy(w) for w in v]
        return v

    return json.dumps(tidy(x), ensure_ascii=False, allow_nan=False)


def _whole(result: Any, names: set[str]) -> Any:
    """Settings of whole numbers as they were used."""
    if isinstance(result, dict):
        return {k: round(v) if k in names and isinstance(v, float) else _whole(v, names)
                for k, v in result.items()}  # fmt: skip
    if isinstance(result, list):
        return [_whole(v, names) for v in result]
    return result


def _tell(a: StudyArgs, d: dict[str, Any]) -> str:
    r, out = d["result"], a.outputs[0].name
    f = a.factors[0]
    if a.kind == "sweep":
        return _sweep_text(r, f.name)
    if a.kind == "map":
        hi, lo = r["most"], r["least"]
        return (f"{out} is highest, {_say(hi['value'])}, at {_at(a, hi['at'])}, and lowest, "
                f"{_say(lo['value'])}, at {_at(a, lo['at'])}. ")  # fmt: skip
    if a.kind == "sensitivity":
        return _sense_text(r)
    if a.kind == "scatter":
        text = ""
        for row in r["rows"][:3]:
            text += (f"{row['output']}: mean {_say(row['mean'])}, standard deviation "
                     f"{_say(row['sd'])}, 95 % between {_say(row['low'])} and "
                     f"{_say(row['high'])}. ")  # fmt: skip
            if "breaks" in row:
                text += (
                    f"Its limit is broken in {100 * row['breaks']:.3g} % of the settings that "
                    f"gave an answer ("
                    f"{100 * row['breaks_low']:.2g} to {100 * row['breaks_high']:.2g} %). "
                )
        return text
    if a.kind == "best":
        aim = {"least": "lowest", "most": "highest"}.get(a.goal, f"closest to {_say(a.target)}")
        if not r["found"]:
            return ("No setting in these ranges keeps all limits. The nearest: "
                    f"{_pairs(r['setting'])} gives {_pairs(r['outputs'])}. ")  # fmt: skip
        text = f"{out} is {aim} at {_pairs(r['setting'])}: {_pairs(r['outputs'])}. "
        if r["edge"]:
            text += f"{', '.join(r['edge'])} at the edge of its range: a wider one may be better. "
        if r.get("wide"):
            return text + f"Best of {r['runs']} settings tried all over the ranges. "
        return text + (f"Best of only {r['runs']} settings: a clearly better one may exist. ")
    if a.kind == "limits":
        return _limit_text(r)
    text = ""
    for m in r["models"][:3]:
        c = m["chosen"]
        off = f"off by {100 * c['share']:.2g} % of its range on runs left out of the fit"
        if c["share"] < 1e-9:
            off = "exact for every run"
        if c["coef"]:
            if c["kind"] == "power":
                law = "".join(f"·{f.name}^{_say(float(p))}"
                              for f, p in zip(a.factors, c["coef"][1:], strict=True))  # fmt: skip
                text += f"{m['output']} ≈ {_say(math.exp(c['coef'][0]))}{law}, {off}. "
                continue
            how = "straight" if c["kind"].startswith("line") else "square"
            text += f"{m['output']}: a {how} formula with {len(c['coef'])} terms, {off}. "
        else:
            text += f"{m['output']}: no small formula fits; a smooth surface is {off}. "
    return text + "It holds only inside these ranges. "


def _at(a: StudyArgs, at: list[float]) -> str:
    return ", ".join(f"{f.name} = {_say(float(v))}" for f, v in zip(a.factors, at, strict=True))


def _sweep_text(r: dict[str, Any], name: str) -> str:
    text = ""
    for f in r["facts"][:3]:
        lo, hi = _apart(f["least"], f["most"])
        ends = f"from {lo} at {name} = {_say(f['least_at'])} to {hi} at {_say(f['most_at'])}"
        if f["course"] == "even":
            text += f"{f['output']} does not change with {name}. "
        elif f["course"] == "turns":
            text += f"{f['output']} rises and falls with {name}, {ends}. "
        else:
            text += f"{f['output']} {f['course']} with {name}, {ends}. "
        if f["power"] is not None and f["course"] != "even":
            text += f"It follows {name} to the power {f['power']:.3g} within 2 %. "
    return text


def _apart(a: float, b: float) -> tuple[str, str]:
    """Two numbers with enough figures to tell them apart."""
    for n in range(4, 13):
        x, y = f"{a:.{n}g}", f"{b:.{n}g}"
        if x != y and abs(float(y) - float(x) - (b - a)) <= 0.05 * abs(b - a):
            break
    return x, y


def _sense_text(r: dict[str, Any]) -> str:
    text = ""
    for t in r["tables"][:3]:
        if t["still"]:
            text += f"Nothing here changes {t['output']}. "
            continue
        rows = t["rows"][:4]
        if r["method"] == "sobol":
            text += f"{t['output']} is ruled by " + ", ".join(
                f"{q['factor']} ({100 * min(max(q['whole'], 0), 1):.0f} "
                f"± {100 * q['whole_err']:.0f} %)"
                for q in rows) + " of its variance, pairs counted with each partner. "  # fmt: skip
        else:
            text += f"{t['output']} moves most with " + ", ".join(
                f"{q['factor']} ({_say(q['signed'])})" for q in rows if q["effect"] is not None
            ) + " over the whole range each; a rough order from few runs. "  # fmt: skip
    return text


def _limit_text(r: dict[str, Any]) -> str:
    if r["broken_now"]:
        return f"Today's setting already breaks the limit of {r['broken_now']}. "
    text = ""
    for row in r["rows"][:6]:
        parts = []
        for side, word in (("down", "down"), ("up", "up")):
            got = row[side]
            if got is not None:
                far = "" if got["change"] is None else f" ({100 * got['change']:+.0f} %)"
                parts.append(f"{word} to {_say(got['value'])}{far}, then {got['breaks']} breaks")
        text += f"{row['factor']} (now {_say(row['base'])}): " + (
            "; ".join(parts)
            or f"no break found in {row['tried']} settings over its range (one narrower than "
            f"about {_say((row['range'][1] - row['range'][0]) / max(1, row['tried']))} may be "
            "missed)"
        ) + ". "  # fmt: skip
    return text + "Each factor alone, the others as they are now. "


async def _benchmarks(a: BenchArgs, ctx: ToolContext) -> LabOut:
    lab = _service(ctx)
    cases = [c for c in benchmarks.CASES if (not a.field or c.field == a.field.lower().strip())
             and (a.slow or not c.slow)]  # fmt: skip
    if not cases:
        raise ToolError("invalid_params", "no reference cases for this field; there are cases "
                        "for " + ", ".join(benchmarks.fields()))  # fmt: skip
    rows, held = [], {}
    for c in cases:
        key = c.tool + json.dumps(c.args, sort_keys=True)
        if key not in held:
            args = {k: benchmarks.hollomon() if v == "@hollomon" else v for k, v in c.args.items()}
            start = time.monotonic()
            try:
                rec = await _call(ctx, c.tool, args)
                held[key] = (_body(rec.result["output"]), "", rec.id, time.monotonic() - start)
            except ToolError as exc:
                if exc.code == "cancelled":
                    raise
                held[key] = (None, exc.message[:200], "", time.monotonic() - start)
        out, error, execution, took = held[key]
        value = None if out is None else _dig(out, c.output)
        if value is None and not error:
            error = f"the result has no number {c.output}"
        row = benchmarks.judge(c, value, error)
        rows.append({**row, "execution": execution, "seconds": took,
                     "version": lab.tools.registry.get(c.tool).definition.version
                     if not error else ""})  # fmt: skip
    ran = [r for r in rows if r["passed"] is not None]
    passed = sum(bool(r["passed"]) for r in ran)
    measured = [r for r in ran if r["basis"] == "measurement"]
    text = f"{passed} of {len(ran)} reference cases lie within their tolerance"
    text += f"; {len(rows) - len(ran)} could not be run here. " if len(ran) < len(rows) else ". "
    for r in rows:
        if r["passed"] is False:
            text += (
                f"Outside: {r['title']} ({_say(r['value'])} instead of {_say(r['reference'])}). "
            )
    if ran:
        worst = max(ran, key=lambda r: abs(r["relative_pct"]) / r["tolerance_pct"])
        text += (f"Closest to its limit: {worst['title']}, {worst['relative_pct']:+.2g} % of "
                 f"±{worst['tolerance_pct']:g} %. ")  # fmt: skip
    text += (f"Only {len(measured)} of them compare with a measurement, the others with "
             "published or exact values. ")  # fmt: skip
    data = {"rows": rows, "passed": passed, "ran": len(ran), "fields": benchmarks.fields()}
    return LabOut(tool="lab.benchmarks", data=json.loads(_json(data)), text=text)


async def _fields(_a: NoArgs, ctx: ToolContext) -> LabOut:
    known = {t.definition.id for t in _service(ctx).tools.registry.list()}
    rows = coverage.table(list(benchmarks.CASES), known)
    n = {k: [r["field"] for r in rows if r["level"] == k] for k in ("models", "partly", "reading")}
    text = (
        f"{len(rows)} fields. Own calculations: {', '.join(n['models'])}. In part: "
        f"{', '.join(n['partly'])}. Reading and history only: {', '.join(n['reading'])}. In every "
        "field but the last ones a model can be written as equations and experimented on."
    )
    return LabOut(tool="lab.fields", data={"rows": rows}, text=text)


def _refused(exc: ValueError) -> ToolError:
    return ToolError("invalid_params", str(exc))


async def _records(a: RecordsArgs, ctx: ToolContext) -> LabOut:
    store = _service(ctx).store
    try:
        if a.id:
            state = store.get(a.id)
            text = (
                f"{state['title']}: {record.standing(state)}. {len(state['runs'])} runs, "
                f"{len(state['checks'])} checks, {len(state['failures'])} failures "
                f"({len(record.open_failures(state))} open), stage {state['stage']}."
            )
            data = {"id": a.id, "state": state, "standing": record.standing(state),
                    "report": report.write(state)}  # fmt: skip
            return LabOut(tool="lab.records", data=data, text=text)
    except ValueError as exc:
        raise _refused(exc) from exc
    if a.sources:
        found = store.sources(a.find, a.kind)
        return LabOut(tool="lab.records", data={"sources": found}, text=f"{len(found)} sources.")
    rows = store.all()
    text = f"{len(rows)} investigations" + (
        ": " + "; ".join(f"{r['title']} ({r['stage']})" for r in rows[:6]) if rows else ""
    )
    return LabOut(tool="lab.records", data={"investigations": rows, "labels": [
        {"id": x.id, "name": x.name, "needs": x.needs} for x in evidence.LABELS.values()]},
        text=text + ".")  # fmt: skip


def _full(ctx: ToolContext, rec: Any) -> dict[str, Any]:
    """The arguments with the defaults that the tool added: they were put in as well."""
    try:
        tool = _service(ctx).tools.registry.get(rec.tool_id)
        full: dict[str, Any] = tool.input_model(**rec.arguments).model_dump()
        return full
    except (ToolError, ValueError, AttributeError):
        return dict(rec.arguments)


def _made_of(
    text: str, outputs: dict[str, float], starts: dict[str, float]
) -> tuple[list[str], dict[str, tuple[str, float]]]:
    """Given names of a model, and values that are only multiples of another. A state that can
    never move counts as given, but not one that moved in this run, however late."""
    if not text.strip():
        return [], {}
    from vector.inquiry.formula import Model

    try:
        m = Model(text)
        moved = {
            k for k in m.rates
            if outputs.get(f"{k}.most") != outputs.get(f"{k}.least")
            or outputs.get(k, starts.get(k)) != starts.get(k)
        }  # fmt: skip
        return [*m.given(), *(k for k in m.still() if k not in moved)], m.roots()
    except ValueError:
        return [], {}


def _kept(rec: Any, full: dict[str, Any] | None = None) -> dict[str, Any]:
    """A run as the investigation keeps it, taken from the stored tool execution."""
    args = dict(rec.arguments)
    out = (rec.result or {}).get("output") or {}
    body = _body(out)
    if rec.tool_id == "lab.study":
        # a study is told by its factors and by the results at the starting values
        settings = {"kind": args.get("kind", "sweep"), "of": args.get("tool") or "equations", **{
            f["name"]: f"{f['low']:g} to {f['high']:g}" for f in args["factors"]}}  # fmt: skip
        outputs = flat(body.get("base", {}))
    else:
        settings = {k: v for k, v in args.items() if isinstance(v, str) and len(v) < 60}
        settings |= flat(args, 40)
        outputs = flat(body, 120)
        if rec.tool_id == "lab.model":  # what was calculated comes before what was given
            outputs = {k: outputs[k] for k in body.get("names", []) if k in outputs} | outputs
    ok = rec.status == "completed"
    text = str(args.get("model") or "")
    starts = flat(body.get("starts", {}))
    given, roots = _made_of(text, outputs, starts) if ok else ([], {})
    return {
        "tool": rec.tool_id, "version": rec.tool_version, "execution": rec.id, "ok": ok,
        "error": "" if ok else str((rec.error or {}).get("message") or rec.status)[:500],
        "settings": settings, "given": given, "roots": roots, "defaults": flat(full or {}),
        "starts": starts, "equations": text[:4000], "outputs": outputs,
        "text": str(out.get("text", ""))[:2000],
    }  # fmt: skip


async def _record(a: RecordArgs, ctx: ToolContext) -> LabOut:
    lab, mine = _service(ctx), ctx.actor.startswith("user:")
    try:
        if a.action == "source":
            got = lab.store.add_source(a.kind or "note", a.title, a.ref, ctx.actor,
                                       read=a.read and mine, note=a.note)  # fmt: skip
            return LabOut(tool="lab.record", data={"source": got}, text=f"Kept: {got['title']}.")
        if a.action == "create":
            state = record.new(a.title or a.question[:80], a.question)
            key = lab.store.create(state, ctx.actor)
            return _state(key, state, "Investigation opened.", None)
        if a.action == "run":
            rec = lab.tools.get_record(a.execution)
            if rec.status in ("proposed", "running", "awaiting_approval"):
                raise ToolError("invalid_params", "this run has not finished")
            kept = _kept(rec, _full(ctx, rec))
            state, got = lab.store.change(a.id, lambda s: _add_run(s, kept, a.failure))
        else:
            source = lab.store.source(a.source) if a.action == "cite" else None

            def work(s: dict[str, Any]) -> Any:
                if source is not None:
                    return record.cite(s, source)
                if a.action == "entry":
                    return record.add(s, a.stage, a.label, a.text, sources=a.sources, refs=a.refs,
                                      because=a.because, waive=a.waive, by=ctx.actor)  # fmt: skip
                if a.action == "analyze":
                    return record.analyse(s, a.failure, a.text)
                if a.action == "repair":
                    return record.repair(s, a.failure, a.text)
                if a.action == "correct":
                    return record.correct(s, a.failure, a.reference, a.text, ctx.actor)
                got = record.check(s, a.run, a.output, a.reference, a.tolerance_pct, a.against,
                                   a.note, ctx.actor)  # fmt: skip
                record.reach(s, "validation", "left out before the check")
                return got

            state, got = lab.store.change(a.id, work)
    except ValueError as exc:
        raise _refused(exc) from exc
    return _state(a.id, state, f"{got['id']} kept.", got)


def _add_run(state: dict[str, Any], kept: dict[str, Any], failure: str) -> dict[str, Any]:
    got = record.run(state, kept, failure)
    record.reach(state, "simulation", "left out before the first run")
    return got


def _state(key: str, state: dict[str, Any], text: str, got: Any) -> LabOut:
    data = {"id": key, "standing": record.standing(state), "kept": got}
    return LabOut(tool="lab.record", data=data, text=f"{text} {record.standing(state)}.")


def _by(ctx: ToolContext, state: dict[str, Any], *a: Any, **k: Any) -> None:
    record.add(state, *a, **k, by=ctx.actor)


async def _investigate(a: InvestigateArgs, ctx: ToolContext) -> LabOut:
    """The whole way in one request: question, sources, model, runs, analysis, check, report."""
    lab = _service(ctx)
    rig = Rig(a, ctx)  # refuses a target that cannot be used before anything is written
    try:
        state = record.new(a.title or a.question[:80], a.question)
    except ValueError as exc:
        raise _refused(exc) from exc
    said: list[str] = []
    against = await _read(a, ctx, state, said)
    if a.tool:
        d = rig.tool.definition
        what = f"VECTOR's calculation {a.tool} ({d.name}, version {d.version}): {d.description}"
    else:
        what = "Equations: " + "; ".join(x.strip() for x in a.model.splitlines() if x.strip())
    _by(ctx, state, "formalization", "design", what)
    base = rig.base()
    _by(ctx, state, "model", "design", "Values: " + (_pairs(base, 30) or "none")
               + ". They are assumptions unless a source is named.")  # fmt: skip
    args = a.args if a.tool else {"model": a.model, "end": a.end}
    rec = await _call(ctx, a.tool or "lab.model", dict(args), keep=True)
    first = _add_run(state, _kept(rec, _full(ctx, rec)), "")
    if first["ok"]:
        _by(ctx, state, "simulation", "simulated", first["text"] or "The model gives an answer.",
                   refs=[first["id"]])  # fmt: skip
        said.append(first["text"])
    else:
        said.append(f"The model failed: {first['error']}. Say why, change it and run it again.")
    studied = None
    if first["ok"] and a.factors:
        kind = a.kind or ("sweep" if len(a.factors) == 1 else "sensitivity")
        rec = await _call(ctx, "lab.study", {
            "kind": kind, "model": a.model, "end": a.end, "tool": a.tool, "args": a.args,
            "factors": [f.model_dump() for f in a.factors],
            "outputs": [o.model_dump() for o in a.outputs], "goal": a.goal, "target": a.target,
            "seconds": a.seconds,
        }, keep=True)  # fmt: skip
        studied = _add_run(state, _kept(rec), "")
        if studied["ok"]:
            _by(ctx, state, "analysis", "simulated", studied["text"], refs=[studied["id"]])
            said.append(studied["text"])
        else:
            said.append(f"The experiment failed: {studied['error']}.")
    c, ref = None, a.reference
    if first["ok"] and ref and against:
        try:
            c = record.check(
                state, first["id"], ref.output, ref.value, ref.tolerance_pct, against, by=ctx.actor
            )
        except ValueError as exc:  # what was calculated is kept without the check
            c = None
            said.append(f"Not checked: {exc}.")
    if c is not None and ref is not None:
        off = "" if c["relative"] is None else f", {100 * c['relative']:+.3g} %"
        line = (f"{ref.output} is {_say(c['value'])}, the reference {_say(ref.value)}{off} "
                f"(allowed ±{ref.tolerance_pct:g} %)")  # fmt: skip
        if evidence.confirmed(c):
            _by(
                ctx,
                state,
                "validation",
                "validated",
                line + ".",
                refs=[c["id"]],
                sources=[against],
                waive="no experiment on the model was asked for",
            )
        elif c["passed"]:
            line += (". The reference was not confirmed by the owner, so this is no validation"
                     if not evidence.owner(c)
                     else ". So wide an agreement is no validation")  # fmt: skip
            _by(ctx, state, "validation", "simulated", line + ".", refs=[first["id"], c["id"]],
                       sources=[against], waive="no experiment on the model was asked for",
                       )  # fmt: skip
        else:
            line += ": the check failed" + _reach_of(rec, ref)
        said.append(line + ".")
    if not record.open_failures(state):
        _by(ctx, state, "documentation", "design", "Report written by VECTOR from the entries "
                   "above.", waive="nothing to compare with was given")  # fmt: skip
    key = lab.store.create(state, ctx.actor)
    data = {"id": key, "state": state, "standing": record.standing(state),
            "report": report.write(state), "execution": first["execution"],
            "study": studied["execution"] if studied else None}  # fmt: skip
    text = " ".join(said) + f" State of the model: {record.standing(state)}."
    return LabOut(tool="lab.investigate", data=json.loads(_json(data)), text=text)


def _reach_of(rec: Any, ref: Reference) -> str:
    """Could a change inside the ranges tried bring the reference?"""
    out = _body((rec.result or {}).get("output") or {})
    rows = out.get("result", {}) if isinstance(out, dict) and rec.tool_id == "lab.study" else {}
    for f in rows.get("facts", []) if isinstance(rows, dict) else []:
        if f["output"] == ref.output:
            inside = f["least"] <= ref.value <= f["most"]
            return (". Inside the ranges tried the reference can be reached: the assumed values "
                    "may be wrong" if inside else ". No setting tried reaches the reference: the "
                    "model itself may be wrong")  # fmt: skip
    return ""


async def _read(a: InvestigateArgs, ctx: ToolContext, state: dict[str, Any],
                said: list[str]) -> str:  # fmt: skip
    """Sources first. A search that Guardian does not allow now is written down as left out."""
    lab, against = _service(ctx), ""
    if a.reference:
        r = a.reference
        s = lab.store.add_source(r.kind, r.title, r.ref, ctx.actor)
        against = record.cite(state, s)["id"]
        _by(ctx, state, "research", "fact", f"Reference for {r.output}: {_say(r.value)}",
                   sources=[against])  # fmt: skip
    why = "no search for published work was asked for"
    if a.literature:
        why = "the search for published work gave nothing"
        try:
            rec = await _call(
                ctx,
                "web.search_scholarly",
                {"query": a.question[:200], "provider": "openalex", "max_results": 6},
            )
            for hit in (rec.result["output"].get("results") or [])[:6]:
                title, url = str(hit.get("title") or ""), str(hit.get("url") or "")
                if title and url:
                    s = lab.store.add_source("paper", title, url, ctx.actor,
                                             note="found by a search, not read")  # fmt: skip
                    record.cite(state, s)
        except (ToolError, ValueError) as exc:
            why = f"the search for published work could not run: {str(exc)[:200]}"
    found = [s for s in state["sources"] if s["id"] != against]
    if found:
        _by(ctx, state, "research", "design", f"{len(found)} published works found by a search; "
                   "they are not read yet, so nothing here rests on them.",
                   refs=[], sources=[s["id"] for s in found])  # fmt: skip
        said.append(f"{len(found)} published works found, not read.")
    elif not against:
        state["waived"]["research"] = why
        said.append(f"Research left out: {why}.")
    return against


# ---- definitions -----------------------------------------------------------------------------


def _health(ctx: ToolContext) -> tuple[str, list[str]]:
    if importlib.util.find_spec("scipy") is None:
        return "unavailable", ["SciPy not installed (backend 'numerical' extra)"]
    if ctx.lab is None:
        return "unavailable", ["the laboratory is not configured"]
    return "available", []


Handler = Callable[[Any, ToolContext], Awaitable[LabOut]]


def _guard(fn: Handler) -> Handler:
    async def run(a: Any, ctx: ToolContext) -> LabOut:
        try:
            return await fn(a, ctx)
        except ImportError as exc:
            raise ToolError("unavailable", "this needs the scientific packages") from exc
        except MemoryError as exc:
            raise ToolError("invalid_params", "this needs too much memory") from exc
        except (ValueError, OverflowError, ZeroDivisionError, ArithmeticError) as exc:
            raise ToolError("invalid_params", str(exc) or "outside the model") from exc

    return run


#: key, name, description, arguments, handler, seconds, writes
_TOOLS: list[tuple[str, str, str, type[Args], Handler, float, bool]] = [
    ("model", "Model from equations", "Solve a model written as equations, also with rates of "
     "change in time ('dx/dt = …', 'x(0) = …'), and show its course.",
     ModelArgs, _model, 60, False),
    ("study", "Virtual experiment", "Experiment on a model written as equations or on one of "
     "VECTOR's calculations: sweep one value, map two, find which value matters (sensitivity), "
     "the effect of scatter, the best values within limits, how far each value may move, or a "
     "small formula for the model.", StudyArgs, _study, 300, False),
    ("compare", "Test results against a calculation", "Compare a measured table (CSV) with a model "
     "written as equations or one of VECTOR's calculations: differences, whether the scatter of "
     "the test explains them, courses in time, and values of the model fitted to the results.",
     CompareArgs, _compare, 300, False),
    ("benchmarks", "Benchmarks against references", "Run VECTOR's own models against published "
     "values, exact solutions and measurements and report the errors.",
     BenchArgs, _benchmarks, 300, False),
    ("fields", "Fields covered", "Which fields of science and engineering VECTOR can calculate "
     "in, with what, and what is missing.", NoArgs, _fields, 20, False),
    ("records", "Investigations and sources", "List investigations or sources, or read one "
     "investigation with its report.", RecordsArgs, _records, 20, False),
    ("investigate", "Whole investigation", "Go the whole way for one question: sources, model, "
     "run, experiment, check against a reference, report. Keeps failures open until they are "
     "explained, repaired and run again. With literature=true the question is sent to a "
     "search of published works.", InvestigateArgs, _investigate, 300, True),
    ("record", "Keep in an investigation", "Open an investigation or add a source, an entry with "
     "its evidence label, a finished run, a check, or why a run failed and what was changed.",
     RecordArgs, _record, 20, True),
]  # fmt: skip
ARGS: dict[str, type[Args]] = {t[0]: t[3] for t in _TOOLS}


def _scope(cap: str) -> Callable[[Any, ToolContext], list[tuple[str, str | None]]]:
    return lambda _a, _c: [(cap, None)]


def lab_tools() -> list[Tool]:
    return [
        Tool(
            define(
                id=f"lab.{key}",
                name=name,
                category="science",
                description=text,
                input_model=args,
                output_model=LabOut,
                capabilities=(WRITE if writes else READ,),
                risk=1 if writes else 0,
                side_effect="local_write" if writes else "none",
                status="implemented",
                timeout_s=seconds,
                version="0.5.0",
                idempotent=not writes,
                limits=Limits(max_output_bytes=4_000_000),
                documentation="Methods, labels and limits in docs/lab.md.",
            ),
            args,
            LabOut,
            _guard(fn),
            _scope(WRITE if writes else READ),
            lambda _a, out: ("tool", out.tool.replace(".", ":"), None, [out.text]),
            _health,
        )
        for key, name, text, args, fn, seconds, writes in _TOOLS
    ]
