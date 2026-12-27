"""``lab.compare``: a measured table beside a calculation (Directive #4, capability 17).

The table is read as given: VECTOR did not measure it and cannot know how it was made. A result
fitted to a table is no check of the model by that table; rows kept out of the fit are."""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from vector.tools.base import ToolContext
from vector.tools.lab import (
    _ONE,  # fmt: skip
    LATE,
    MOST_THROUGH,
    LabOut,
    Rig,
    _json,
    _say,
    flat,
)
from vector.tools.models import ToolError

if TYPE_CHECKING:
    from vector.tools.lab import CompareArgs

#: different settings calculated at most, and rows sent back for the picture
MOST, SHOWN = 400, 1500
#: J. D. Forbes, Trans. R. Soc. Edinburgh 21 (1857) 135: water boiling in the Alps and Scotland
EXAMPLE: dict[str, Any] = {
    "model": "L = 40660 [J/mol]\nR = 8.314462618 [J/(mol*K)]\np = 29.92 [inHg]\n"
    "boils = 1/(1/373.124 - R*log(p/29.921)/L) - 273.15 [°C]",
    "csv": "p (inHg),boils (°F)\n" + "\n".join(
        f"{p},{t}" for p, t in zip(
            (20.79, 20.79, 22.40, 22.67, 23.15, 23.35, 23.89, 23.99, 24.02, 24.01, 25.14, 26.57,
             28.49, 27.76, 29.04, 29.88, 30.06),
            (194.5, 194.3, 197.9, 198.4, 199.4, 199.9, 200.9, 201.1, 201.4, 201.3, 203.6, 204.6,
             209.5, 208.6, 210.7, 211.9, 212.2), strict=True)),
}  # fmt: skip
SOURCE = "J. D. Forbes, Transactions of the Royal Society of Edinburgh 21 (1857) 135-143"
#: units at the end of an argument name of VECTOR's calculations ("load_n", "speed_m_s")
_ENDS = {
    "mm": "mm", "m": "m", "um": "µm", "cm": "cm", "n": "N", "kn": "kN", "mpa": "MPa", "gpa": "GPa",
    "kpa": "kPa", "pa": "Pa", "bar": "bar", "c": "°C", "w": "W", "kw": "kW", "mw": "mW", "kg": "kg",
    "g": "g", "s": "s", "ms": "ms", "us": "µs", "min": "min", "h": "h", "v": "V", "mv": "mV",
    "a": "A", "ma": "mA", "ohm": "ohm", "hz": "Hz", "khz": "kHz", "deg": "deg", "rad": "rad",
    "rpm": "rpm", "j": "J", "kj": "kJ", "wh": "Wh", "mah": "mAh", "pct": "%", "m_s": "m/s",
    "m_min": "m/min", "km_h": "km/h", "mm_s": "mm/s", "m2": "m²", "mm2": "mm²", "m3": "m³",
    "cm3": "cm³", "kg_m3": "kg/m³", "cm3_s": "cm³/s", "l_min": "l/min", "rad_s": "rad/s",
    "g_min": "g/min", "n_mm": "N/mm", "n_m": "N/m", "w_mk": "W/(m*K)", "db": "",
}  # fmt: skip
_WORD = re.compile(r"[A-Za-zµμΩ°%][A-Za-zµμΩ°%]{0,11}")


def unit_of(name: str) -> str:
    """Unit at the end of an argument name, "" when it is not certain."""
    parts = name.rsplit(".", 1)[-1].lower().split("_")
    for k in (2, 1):
        if len(parts) > k and (got := _ENDS.get("_".join(parts[-k:]))):
            return got
    return ""


def _product(m: re.Match[str]) -> str:
    return f"/({m[2]}*{m[3]})" if m[1] else f"{m[2]}*{m[3]}"


def _under(m: re.Match[str]) -> str:
    """ "W/m2K" is W/(m2*K); "1/MPa" and "N/mN" stay one unit."""
    from vector.inquiry.match import units

    return m[0] if units(m[1] + m[2]) is not None else f"/({m[1]}*{m[2]})"


def _quantity(unit: str) -> Any:
    """A pint unit, or None when it is unknown. Only short products of unit names get there."""
    from vector.inquiry.match import units

    text = unit.strip().translate(str.maketrans("¹²³⁴·×⋅μ−⁻", "1234***µ--"))
    text = "dimensionless" if text == "1" else text
    text = re.sub(r"(?<=[A-Za-z0-9)]) +(?=[A-Za-z(])", "*", text).replace(" ", "")
    # written together as everywhere: W/mK, Nm, mPas
    text = re.sub(r"/mK$", "/(m*K)", text)
    text = re.sub(r"(/?)(?<![A-Za-z])([kMmµ]?N)(mm?)(?![A-Za-z])", _product, text)
    text = re.sub(r"(/?)(?<![A-Za-z])([kMmµ]?Pa)(s)(?![A-Za-z])", _product, text)
    text = re.sub(r"/([A-Za-z]+\^?\d?)([A-Zµ°][A-Za-z]*\^?\d?)$", _under, text)
    text = re.sub(r"(?<=[A-Za-zµΩ°])\^?(-?[1-4])(?!\d)", r"**\1", text)
    if len(text) > 32 or not _WORD.search(text):
        return None
    text = (
        text.replace("°C", "degC").replace("°F", "degF").replace("°", "deg").replace("%", "percent")
    )
    text = {"C": "degC", "F": "degF", "inHg": "inHg", "rpm": "rpm", "Ω": "ohm"}.get(text, text)
    return units(text.replace("Ω", "ohm"))


def turn(have: str, want: str) -> tuple[Callable[[float], float], str]:
    """How to bring a value from one unit to the other, and what to say about it."""
    if not have or not want or have.replace(" ", "") == want.replace(" ", ""):
        return float, ""
    a, b = _quantity(have), _quantity(want)
    if a is None or b is None:
        return float, f"{have} taken for {want}: one of them is not known here"
    if a.dimensionality != b.dimensionality:
        raise ToolError("invalid_params", f"the table has {have[:24]}, the calculation {want[:24]}:"
                        " these are different quantities")  # fmt: skip
    zero = float(a._REGISTRY.Quantity(0.0, a).to(b).magnitude)
    one = float(a._REGISTRY.Quantity(1.0, a).to(b).magnitude)
    far = float(a._REGISTRY.Quantity(20.0, a).to(b).magnitude)
    if not abs(far - zero - 20 * (one - zero)) <= 1e-6 * abs(far):  # dBm and mW, also NaN
        raise ToolError("invalid_params", f"{have[:24]} and {want[:24]} have no common scale: "
                        "convert the column first")  # fmt: skip
    note = f"{have} turned into {want}"
    if zero and abs(one - zero - 1) < 1e-9:  # °C and K
        note += " as temperatures; for a difference of temperatures give the column in K"
    return lambda x: zero + (one - zero) * x, note


_TIMES = {
    "ms": "ms", "s": "s", "sec": "s", "second": "s", "min": "min", "minute": "min", "h": "h",
    "hr": "h", "hour": "h", "d": "d", "day": "d", "week": "week", "month": "month",
    "year": "year", "yr": "year", "a": "year",
}  # fmt: skip


def _clock(units: list[str]) -> tuple[str, bool]:
    """The time unit a model counts in, and whether that is certain. Certain are only rates and
    times by themselves ("1/h", "min"): 3000 rev/min or 6 l/min say nothing about ``t``."""
    pure, rest = set(), set()
    for u in units:
        t = re.sub(r"[\s()]", "", u).replace("⁻¹", "^-1").replace("**", "^").replace("−", "-")
        m = re.fullmatch(r"1?/([A-Za-z]+)|([A-Za-z]+)\^?-1|([A-Za-z]+)", t)
        word = next((g for g in m.groups() if g), "") if m else ""
        if got := _time(word):
            pure.add(got)
        elif re.fullmatch(r"[kMm]?W|k?N|[kM]?Hz", t):
            rest.add("s")
        else:
            rest |= {_time(w) for w in re.findall(r"[A-Za-z]+", t)} - {""}
    if pure:
        return (pure.pop(), True) if len(pure) == 1 else ("", False)
    return ("s", False) if rest == {"s"} else ("", False)


def _time(word: str) -> str:
    return _TIMES.get(word) or (_TIMES.get(word.rstrip("s"), "") if len(word) > 2 else "")


def _bare(text: str) -> str:
    return re.sub(r"[^\w]+", "_", re.sub(r"[\[(].*", "", text).strip().lower()).strip("_")


def _exact(head: str, names: list[str]) -> str | None:
    plain = re.sub(r"[\[(].*", "", head).strip()
    return plain if plain in names else None


def _find(head: str, names: list[str]) -> str | None:
    """The value a heading names: the same word, or the same without the unit at the end."""
    want = _bare(head)
    if not want:
        return None
    if want in ("time", "الزمن", "الوقت") and "t" in names:
        return "t"
    if (plain := _exact(head, names)) is not None:
        return plain
    last = {k: _bare(k.rsplit(".", 1)[-1]) for k in names}
    same = [k for k, v in last.items() if v == want]
    if not same:

        def short(k: str) -> str:
            end = next((e for n in (2, 1) if (e := "_".join(last[k].split("_")[-n:])) in _ENDS
                        and last[k] != e), "")  # fmt: skip
            return last[k][: -len(end) - 1] if end else last[k]

        same = [k for k in names if short(k) == want]
    return same[0] if len(same) == 1 else None


class Sheet:
    """The table with its columns brought to the units of the calculation."""

    def __init__(self, a: CompareArgs, rig: Rig, results: list[str]) -> None:
        from vector.testlab import table

        rows, comma = table.split(a.csv)
        heads, body = rows[0], rows[1:]
        if all(table._number(c, comma) is not None for c in heads if c):
            raise ToolError("invalid_params", "the first row must hold the headings")
        if len(body) > 1 and not any(table._number(c, comma) is not None for c in body[0]):
            heads = [
                f"{h} ({u})" if u.strip() else h
                for h, u in zip(heads, [c.strip("[]() ") for c in body[0]], strict=False)
            ]
            body = body[1:]  # fmt: skip
        given = [*rig.base(), *(["t"] if rig.model is not None and rig.model.rates else [])]
        said = {c.column.strip(): c for c in a.columns}
        plain = {re.sub(r"[\[(].*", "", h).strip(): h for h in heads}
        for q in said:
            if q not in heads and q not in plain:
                raise ToolError("invalid_params", f"there is no column {q[:60]!r}; there are "
                                + ", ".join(h[:40] for h in heads[:20]))  # fmt: skip
        self.notes: list[str] = []
        self.loose = ""  # the time unit is a guess
        self.settings: dict[str, int] = {}
        self.result, self.test, self.unit, self.test_head = a.output.strip(), -1, "", ""
        turns: dict[int, Callable[[float], float]] = {}
        find = {f.name for f in a.fit}
        free = [n for n in given if n not in find]
        for i, h in enumerate(heads):
            c = said.get(h) or said.get(re.sub(r"[\[(].*", "", h).strip())
            if c is not None and c.name == "-":
                continue
            goals = [self.result] if self.result else results
            # "t" and "T" are two things: the exact word counts before a similar one
            name = c.name if c else _exact(h, [*given, *goals])
            if name is None:
                name = _find(h, free) or _find(h, goals) or _find(h, list(find))
            if name in find:
                raise ToolError(
                    "invalid_params",
                    f"{h[:60]} is a column of the table, so it cannot be fitted as well",
                )
            if name is None:
                continue
            inner = re.search(r"[\[(]([^\])]*)", h)
            have = (c.unit if c else "") or (inner[1].strip() if inner else "")
            want = self._unit(rig, name)
            is_result = name not in given and (rig.model is not None or name in results
                                               or name == self.result)  # fmt: skip
            if is_result:
                if self.test >= 0:
                    raise ToolError("invalid_params", "two columns are results: name one of them "
                                    "with columns")  # fmt: skip
                self.result, self.test, self.test_head = name, i, h
                self.unit = want or have
            elif name in self.settings:
                raise ToolError("invalid_params", f"two columns are {name[:60]}")
            else:
                self.settings[name] = i
            turns[i], note = turn(have, want)
            if name == "t" and rig.model is not None and "t" not in rig.model.units:
                sure = _clock(list(rig.model.units.values()))[1]
                if have and not sure:
                    way = f"turned into {want}" if want and want != have else "taken as it is"
                    self.loose = ("the model does not say in which unit it counts time: "
                                  f"{have} {way}")  # fmt: skip
                    note = ""
            if not note and bool(have) != bool(want):
                note = (f"the model gives no unit for {name}: {have} taken as it is" if have else
                        f"no unit in the heading {h[:40]}: {want} assumed")  # fmt: skip
            if note and not (name == "t" and self.loose):
                self.notes.append(note)
        if self.test < 0:
            raise ToolError("invalid_params", "no column of the table is a result of the "
                            "calculation. Name it with columns; the results are "
                            + ", ".join(results[:30]))  # fmt: skip
        if not self.settings:
            raise ToolError("invalid_params", "no column of the table is a value of the "
                            "calculation. Name it with columns; the values are "
                            + ", ".join(given[:30]))  # fmt: skip
        use = [*self.settings.values(), self.test]
        self.rows: list[list[float]] = []
        self.numbers: list[int] = []
        for n, r in enumerate(body, 1):
            got = [table._number(r[i], comma) if i < len(r) else None for i in use]
            if all(v is not None for v in got):
                self.rows.append([turns[i](float(v or 0.0)) for i, v in zip(use, got, strict=True)])
                self.numbers.append(n)
        self.skipped = len(body) - len(self.rows)
        self.unused = [h[:40] for i, h in enumerate(heads) if i not in use]
        if len(self.rows) < 2:
            raise ToolError("invalid_params", "at least two rows with numbers are needed")
        self.sd = None
        if a.sd is not None:
            f = turns[self.test]
            self.sd = abs(f(a.sd) - f(0.0))

    @staticmethod
    def _unit(rig: Rig, name: str) -> str:
        if rig.model is not None:
            if name == "t" and "t" not in rig.model.units:
                return _clock(list(rig.model.units.values()))[0]
            return str(rig.model.units.get(name.removesuffix(".most").removesuffix(".least"), ""))
        return unit_of(name)


async def compare(a: CompareArgs, ctx: ToolContext) -> LabOut:
    import numpy as np

    from vector.inquiry import match

    if not a.csv.strip():
        raise ToolError("invalid_params", "give the measured table as csv")
    rig = Rig(a, ctx)
    held = rig.base()
    first: dict[str, float] = {}
    if rig.model is not None:
        # without running: everything that has an equation or a rate and is not a given number
        m = rig.model
        results = [k for k in [*m.rates, *m.values] if k not in held]
        lost = [f.name for f in a.fit if f.name not in held]
        if lost:
            raise ToolError("invalid_params", f"{lost[0][:60]!r} is no given value of the model; "
                            "there are " + ", ".join(list(held)[:20]))  # fmt: skip
    else:
        out, _ = await rig.pilot({})
        first = flat(out)
        results = [k for k in first if k not in held]
    sheet = Sheet(a, rig, results)
    if rig.model is None and sheet.result not in first:
        raise ToolError("invalid_params", f"{sheet.result[:60]!r} is no result of {a.tool}; there "
                        "are " + ", ".join(results[:40]))  # fmt: skip
    if rig.model is not None and sheet.result not in results:
        raise ToolError("invalid_params", f"{sheet.result[:60]!r} is not calculated by the model; "
                        "it calculates " + ", ".join(results[:30]))  # fmt: skip
    try:
        await asyncio.wait_for(_ONE.acquire(), 10)
    except TimeoutError as exc:
        raise ToolError("busy", "another study is running: wait for it") from exc
    try:
        return await _work(a, ctx, rig, sheet, held, np, match)
    finally:
        _ONE.release()


async def _work(a: CompareArgs, ctx: ToolContext, rig: Rig, sheet: Sheet, held: dict[str, float],
                np: Any, match: Any) -> LabOut:  # fmt: skip
    names = list(sheet.settings)
    table = np.array(sheet.rows)
    settings, test = table[:, :-1], table[:, -1]
    begin, runs = time.monotonic(), 0
    ends = begin + min(a.seconds, 240)
    in_time = "t" in names and rig.model is not None and bool(rig.model.rates)
    most = MOST if rig.direct else MOST_THROUGH
    thin = 0
    if not in_time:
        places, which = match.together(settings)
        if len(places) > most:
            if not rig.direct:
                raise ToolError("invalid_params", f"{len(places)} settings need as many runs of "
                                f"{a.tool}; at most {most} are made")  # fmt: skip
            keep = np.unique(np.linspace(0, len(places) - 1, most).astype(int))
            on = np.isin(which, keep)
            thin = len(test)
            settings, test = settings[on], test[on]
            sheet.numbers = [n for n, k in zip(sheet.numbers, on, strict=True) if k]

    def told(n: int) -> None:
        nonlocal runs
        runs += n

    async def at(places: Any, change: dict[str, float]) -> Any:
        """Calculated results at some settings; NaN where the calculation refuses."""
        if not in_time:
            rows = [{**change, **dict(zip(names, map(float, x), strict=True))} for x in places]
            got = await rig.many(rows, [sheet.result], ends, told)
            return np.array([g[0] if g else np.nan for g in got])
        j = names.index("t")
        if places[:, j].min() < 0:
            raise ToolError("invalid_params", "the time of the table must begin at 0 or later")
        rest = np.delete(places, j, axis=1)
        others = [n for n in names if n != "t"]
        kinds, of = match.together(rest)
        if len(kinds) > 40:
            raise ToolError("invalid_params", "at most 40 different courses in time")
        out = np.full(len(places), np.nan)
        for i, k in enumerate(kinds):
            on = of == i
            t = places[on, j]
            x = {**change, **dict(zip(others, map(float, k), strict=True))}
            out[on] = await asyncio.to_thread(_course, rig, x, t, sheet.result, ends, np)
            told(1)
        return out

    fitted: dict[str, Any] | None = None
    change: dict[str, float] = {}
    places, which = match.together(settings)
    if a.fit:
        asked = [match.spans(f.name, held.get(f.name), f.low, f.high) for f in a.fit]
        fitted = await _fit(rig, match, at, settings, test, asked, ends, np)
        change = {r["name"]: r["value"] for r in fitted["rows"]}
    before = (await at(places, {}))[which] if a.fit else None
    calc = (await at(places, change))[which]
    ok = np.isfinite(calc)
    if ok.sum() < 2:
        why = next(iter(rig.refused), "no values")
        raise ToolError("invalid_params", f"the calculation gives no result for these rows: {why}")
    numbers = [n for n, k in zip(sheet.numbers, ok, strict=True) if k]
    kept = settings[ok]
    got = match.judge(kept, test[ok], calc[ok], names, sheet.sd, a.limit_pct, len(a.fit))
    if sheet.loose:
        # a wrong time unit looks like a wrong model: no verdict against the model then
        got["loose"] = sheet.loose
        if got["verdict"] in ("differs", "pattern"):
            got["verdict"], got["pattern"], got["open_time"] = "unknown", None, True
    got["worst"]["row"] = numbers[got["worst"].pop("index")]
    got["odd"] = [numbers[i] for i in got["odd"]]
    if before is not None and np.isfinite(before[ok]).all():
        got["before_rmse"] = float(np.sqrt(np.mean((before[ok] - test[ok]) ** 2)))
    step = max(1, math.ceil(len(numbers) / SHOWN))
    points = {"row": numbers[::step], "test": test[ok][::step].tolist(),
              "calc": calc[ok][::step].tolist(),
              "x": {n: kept[::step, j].tolist() for j, n in enumerate(names)}}  # fmt: skip
    got.pop("points")
    lines = await _lines(at, rig, names, kept, change, sheet.result, np, ends)
    example = a.csv == EXAMPLE["csv"]
    notes = list(dict.fromkeys(sheet.notes))
    if sheet.skipped:
        notes.append(f"{sheet.skipped} rows without numbers left out")
    if thin:
        notes.append(f"{len(test)} of {thin} rows used, spread evenly")
    if int((~ok).sum()):
        why = max(rig.refused, key=lambda k: rig.refused[k]) if rig.refused else "no value"
        notes.append(f"{int((~ok).sum())} rows cannot be calculated: {why}")
    if sheet.unused:
        notes.append("columns not used: " + ", ".join(sheet.unused[:8]))
    data = {
        "target": a.tool or "model", "model": a.model, "args": a.args, "result": sheet.result,
        "unit": sheet.unit, "factors": names, "units": {n: sheet._unit(rig, n) for n in names},
        "heading": sheet.test_head, "match": got, "fit": fitted, "points": points, "lines": lines,
        "sd_given": sheet.sd, "notes": notes, "runs": runs, "seconds": time.monotonic() - begin,
        "example": SOURCE if example else "", "base": {f"{sheet.result} (mean difference)":
                                                       got["mean"], "rmse": got["rmse"]},
    }  # fmt: skip
    return LabOut(tool="lab.compare", data=json.loads(_json(data)), text=_tell(data, a))


def _course(rig: Rig, change: dict[str, float], t: Any, result: str, ends: float, np: Any) -> Any:
    from vector.inquiry.formula import FormulaError
    from vector.kernel import budget

    left = ends - time.monotonic()
    if rig.ctx.cancel.is_set():
        raise ToolError("cancelled", "the comparison was cancelled")
    if left <= 0:
        raise ToolError("timeout", LATE)
    end = float(t.max()) or 1.0
    try:
        with budget.limit(max(left, 0.01), rig.ctx.cancel.is_set):
            r = rig.model.run(change, end, 2, 1e-8, set(), [0.0, *map(float, t)])
    except FormulaError as exc:
        rig.refuse(str(exc))
        return np.full(len(t), np.nan)
    if result not in r["line"]:
        return np.full(len(t), r["values"][result])
    line = r["line"]
    return np.asarray(line[result])[np.searchsorted(line["t"], t)]


async def _fit(rig: Rig, match: Any, at: Any, settings: Any, test: Any, asked: list[Any],
               ends: float, np: Any) -> dict[str, Any]:  # fmt: skip
    """The least-squares search runs in a thread and asks this loop for the runs."""
    loop = asyncio.get_running_loop()
    places, which = match.together(settings)
    stop: list[ToolError] = []

    def solve(rows: Any, look: int, start: list[Any]) -> dict[str, Any]:
        some, of = match.together(settings[rows])

        def calc(p: dict[str, float]) -> Any:
            if stop:
                raise stop[0]
            try:
                return asyncio.run_coroutine_threadsafe(at(some, p), loop).result()[of]
            except ToolError as exc:
                stop.append(exc)
                raise

        got: dict[str, Any] = match.fit(calc, test[rows], start, 1e-4 if rig.model else 1e-3, look)
        return got

    everything = np.arange(len(test))
    out = await asyncio.to_thread(solve, everything, 12 if rig.direct else 4, asked)
    out["check"] = None
    m, k = len(places), len(asked)
    if m >= max(8, 3 * k + 2) and time.monotonic() < ends - 2:
        # one setting in four is kept out and predicted
        out_of = np.zeros(m, dtype=bool)
        out_of[2::4] = True
        rows = everything[~out_of[which]]
        warm = [match.Unknown(q.name, q.low, q.high, r["value"])
                for q, r in zip(asked, out["rows"], strict=True)]  # fmt: skip
        try:
            part = await asyncio.to_thread(solve, rows, 0, warm)
            p = {r["name"]: r["value"] for r in part["rows"]}
            left = everything[out_of[which]]
            some, of = match.together(settings[left])
            miss = (await at(some, p))[of] - test[left]
            if np.isfinite(miss).all():
                out["check"] = {"rows": len(left), "rmse": float(np.sqrt(np.mean(miss**2)))}
        except (ToolError, ValueError):
            if rig.ctx.cancel.is_set():
                raise
    return out


async def _lines(at: Any, rig: Rig, names: list[str], kept: Any, change: dict[str, float],
                 result: str, np: Any, ends: float) -> list[dict[str, Any]]:  # fmt: skip
    """Calculated course along the factor with the most settings, one line for each setting of
    the others (at most six)."""
    from vector.inquiry.match import together

    if not rig.direct or time.monotonic() > ends - 1:
        return []
    j = int(np.argmax([len(np.unique(kept[:, i])) for i in range(len(names))]))
    lo, hi = float(kept[:, j].min()), float(kept[:, j].max())
    others, _ = together(np.delete(kept, j, axis=1))
    if not lo < hi or len(others) > 6:
        return []
    n = 121 if rig.model is not None else 25
    wide = lo > 0 and hi / lo > 50 and names[j] != "t"
    x = np.geomspace(lo, hi, n) if wide else np.linspace(lo, hi, n)
    if names[j] in rig.whole:
        x = np.unique(np.round(x))
    out = []
    for k in others:
        try:
            y = await at(np.insert(np.tile(k, (len(x), 1)), j, x, axis=1), change)
        except ToolError as exc:
            if exc.code == "cancelled":
                raise
            break
        rest = [n for i, n in enumerate(names) if i != j]
        out.append({"factor": names[j], "at": dict(zip(rest, map(float, k), strict=True)),
                    "x": x.tolist(), "y": y.tolist()})  # fmt: skip
    return out


def _tell(d: dict[str, Any], a: CompareArgs) -> str:
    m, unit = d["match"], f" {d['unit']}" if d["unit"] else ""
    of = "" if m["of"] == "value" else " of the measured range"
    n = m["rows"]
    text = ""
    if d["example"]:
        text = f"Example with published measurements ({d['example']}). "
    if d["fit"]:
        parts = []
        for r in d["fit"]["rows"]:
            u = f" {q}" if (q := _model_unit(d, r["name"])) else ""
            if r["free"]:
                parts.append(f"{r['name']} cannot be found from these results alone")
            elif r["edge"]:
                parts.append(f"{r['name']} runs into the {r['edge']} end of its range, "
                             f"{_say(r['value'])}{u}: the best value lies outside, so give a "
                             "wider range with low and high")  # fmt: skip
            else:
                parts.append(f"{r['name']} = {_say(r['value'])}{u} (95 % range "
                             f"{_say(r['range'][0])} to {_say(r['range'][1])})")  # fmt: skip
        text += f"Fitted to {n} rows: {'; '.join(parts)}. "
        for t in d["fit"]["tied"][:2]:
            if not any(r["free"] for r in d["fit"]["rows"]):
                text += (f"{t['a']} and {t['b']} can hardly be told apart: a change of one is "
                         "made up for by the other. ")  # fmt: skip
        if not d["fit"]["settled"]:
            text += "The search stopped before it settled, so do not rely on these values. "
    if m.get("loose"):
        text += f"Note: {m['loose']}. "
        if m.get("open_time") or d["fit"]:
            text += "Give a rate or a time of the model its unit, such as k = 0.5 [1/s]. "
    average = "on average neither high nor low"
    if abs(m["mean"]) > 0.01 * m["rmse"]:
        way = "high" if m["mean"] > 0 else "low"
        average = f"on average {_say(abs(m['mean']))}{unit} too {way}"
    text += (f"{n} rows compared: the calculated {d['result']} is off by {_say(m['rmse'])}{unit} "
             f"({m['rms_pct']:.2g} %{of}) on the whole, {average}; "
             f"most in row {m['worst']['row']}, by "
             f"{_say(abs(m['worst']['difference']))}{unit}. ")  # fmt: skip
    if m.get("sd_refuted"):
        text += (f"The scatter given ({_say(m['sd_refuted'])}{unit}) cannot be right: the repeated "
                 f"rows differ by {_say(m['repeat_sd'])}{unit}; that is used. ")  # fmt: skip
    if m.get("same"):
        text += "Calculation and table are the same but for rounding. "
    elif m["verdict"] == "agrees":
        text += (f"That is no more than the scatter of the test ({_say(m['sd'])}{unit}) explains: "
                 "the results do not contradict the model. ")  # fmt: skip
    elif m["verdict"] == "differs":
        text += (f"That is more than the scatter of the test ({_say(m['sd'])}{unit}) explains: "
                 "the model misses something, or the test has an error of its own. ")  # fmt: skip
    p = m["pattern"]
    if p and p["kind"] == "waves":
        text += (f"The difference follows a course along {p['factor']} instead of jumping about, "
                 "so scatter alone does not explain it. ")  # fmt: skip
    elif p and p["kind"] == "offset":
        text += (f"The calculated value is too {'high' if p['r'] > 0 else 'low'} nearly everywhere"
                 f", typically by {_say(abs(p['r']))}{unit}: look for a shifted zero, a wrong "
                 "calibration or something the model leaves out. ")  # fmt: skip
    elif p:
        text += (f"The calculated value {'rises' if p['kind'] == 'grows' else 'falls'} against "
                 f"the measured one as {p['factor']} grows. ")  # fmt: skip
    if m.get("open_time"):
        text += ("They do not fit, but a wrong time unit would look the same, so there is no "
                 "verdict on the model. ")  # fmt: skip
    elif m.get("few_repeats") and p:
        text += "Too few rows are repeated to say how much of the rest is scatter. "
    elif m.get("few_repeats"):
        more = f"{m['repeats']} repeated row{'s' if m['repeats'] > 1 else ''}"
        text += (f"That is more than the scatter seen in the repeats ({_say(m['sd'])}{unit}), but "
                 f"{more} cannot settle how large the scatter is, so it is open whether the "
                 "model is wrong: measure more settings twice or give the scatter. ")  # fmt: skip
    elif m["verdict"] == "unknown" and m["repeats"]:
        text += ("The repeated rows are exactly the same, perhaps rounded, so the scatter of the "
                 "test stays unknown and with it the verdict. ")  # fmt: skip
    elif m["verdict"] == "unknown":
        text += ("Whether scatter of the test explains it is open: no setting was measured twice "
                 "and no scatter is given. ")  # fmt: skip
    if m["odd"]:
        text += (f"Row{'s' if len(m['odd']) > 1 else ''} {', '.join(map(str, m['odd']))} "
                 f"lie{'' if len(m['odd']) > 1 else 's'} far outside the others: look at how "
                 f"{'they were' if len(m['odd']) > 1 else 'it was'} measured. ")  # fmt: skip
    if "limit" in m:
        q = m["limit"]
        text += (f"Within {q['pct']:g} %: {q['within']} of {q['of']} settings"
                 f"{'' if q['ok'] else ', so the limit is not kept'}. ")  # fmt: skip
    if d["fit"]:
        c = d["fit"]["check"]
        text += ("A model fitted to a table is not proven by the same table"
                 + (f"; fitted without {c['rows']} of the rows it predicts these within "
                    f"{_say(c['rmse'])}{unit}" if c else "") + ". ")  # fmt: skip
    if d["notes"]:
        text += f"Note: {'; '.join(d['notes'])}. "
    if not d["example"]:
        text += "The table is taken as you gave it; VECTOR measured nothing."
    return text.strip()


def _model_unit(d: dict[str, Any], name: str) -> str:
    if d["target"] != "model":
        return unit_of(name)
    m = re.search(rf"(?m)^\s*{re.escape(name)}\s*=[^\[\n#]*\[([^\]]*)\]", d["model"])
    return m[1].strip() if m else ""
