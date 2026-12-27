"""Machine system tools (``vector.systems``; Directive #4 capabilities 8, 10-12): control loops,
batteries and wiring, heat networks, failure analysis, reliability and stop logic. Pure
computation (R0, ``system.model``). Methods, checks and limits: docs/systems.md."""

from __future__ import annotations

import math
import re
from typing import Annotated, Any, Literal

from pydantic import Field

from vector.tools.base import Args, Tool, ToolContext, define
from vector.tools.models import Limits
from vector.tools.sensing import Model, Num, SensorOut, _f, _health, _sources, handler

CAP = "system.model"
NOTE = "Model, not a measurement."
Text = Annotated[str, Field(max_length=6000)]


def _numbers(text: str, what: str, most: int = 12) -> list[float]:
    parts = [p for p in re.split(r"[,\s]+", text.strip()) if p]
    try:
        out = [float(p) for p in parts]
    except ValueError as exc:
        raise ValueError(f"{what}: {exc}") from exc
    if not out or len(out) > most or not all(math.isfinite(x) and abs(x) <= 1e12 for x in out):
        raise ValueError(f"{what}: give 1 to {most} numbers")
    return out


def _rows(text: str, what: str, most: int = 40) -> list[list[str]]:
    rows = [[c.strip() for c in ln.split(",")] for ln in re.split(r"[\n;]", text) if ln.strip()]
    if len(rows) > most:
        raise ValueError(f"{what}: at most {most} lines")
    for r in rows:
        if any(len(c) > 80 for c in r):
            raise ValueError(f"{what}: an entry is longer than 80 characters")
    return rows


def _num(cell: str, what: str, lo: float = 0.0, hi: float = 1e9) -> float:
    try:
        x = float(cell)
    except ValueError as exc:
        raise ValueError(f"{what}: {cell!r} is no number") from exc
    if not lo <= x <= hi:
        raise ValueError(f"{what}: {cell} is outside {lo:g} to {hi:g}")
    return x


def _at(
    row: list[str], i: int, what: str, default: float, lo: float = 0.0, hi: float = 1e9
) -> float:
    return _num(row[i], what, lo, hi) if len(row) > i and row[i] else default


# ---- control loop


class ControlArgs(Args):
    """PID loop for a plant num(s)/den(s) or a driven axis (torque in, angle out)."""

    plant: Literal["axis", "motor_speed", "custom"] = "axis"
    inertia: Num = _f(1e-9, 1e6, 0.05, "axis or motor: moment of inertia, kg·m²")
    friction: Num = _f(0, 1e6, 0.1, "axis or motor: torque per speed, N·m·s/rad")
    torque_nm_a: Num = _f(1e-6, 1e4, 0.05, "motor_speed: torque constant")
    ohm: Num = _f(1e-4, 1e4, 0.5, "motor_speed: winding resistance")
    millihenry: Num = _f(0, 1e4, 0.5, "motor_speed: winding inductance")
    num: str = Field("1", max_length=200, description="custom: numerator, highest power of s first")
    den: str = Field("1, 1, 0", max_length=200, description="custom: denominator")
    dead_ms: Num = _f(0, 1e5, 0.0, "dead time of the plant")
    crossover_hz: Num = _f(1e-4, 1e4, 3.0, "how fast the loop is")
    phase_margin_deg: Num = _f(20, 85, 60.0)
    kind: Literal["auto", "p", "pi", "pid"] = "auto"
    sample_hz: Num = _f(0.01, 1e5, 500.0, "readings per second of the controller")
    target: Num = _f(-1e6, 1e6, 1.0)
    limit: Num | None = _f(1e-9, 1e9, None, "greatest output of the controller")
    push: Num = _f(-1e9, 1e9, 0.0, "steady disturbance at the input of the plant from half time on")
    vary: Num = _f(1, 20, 2.0, "check the loop with the plant this many times stronger and weaker")
    end_s: Num | None = _f(1e-4, 1e5, None, "length of the course")


def _control(a: ControlArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.systems import control as C

    if a.plant == "axis":
        num, den = [1.0], [a.inertia, a.friction, 0.0]
    elif a.plant == "motor_speed":
        k, h = a.torque_nm_a, a.millihenry / 1000
        den = [a.inertia * h, a.inertia * a.ohm + a.friction * h, a.friction * a.ohm + k * k]
        num, den = [k], den if h else den[1:]
    else:
        num, den = _numbers(a.num, "num", 7), _numbers(a.den, "den", 7)
    p, ts = C.Plant(tuple(num), tuple(den), a.dead_ms / 1000), 1 / a.sample_hz
    c, info = C.design(p, a.crossover_hz, a.phase_margin_deg, a.kind, ts)
    held = 1.5 * ts
    m = C.margins(p, c, held)
    ok = C.stable(p, c, held)
    around = []
    for k in (1 / a.vary, a.vary):
        q = C.Plant(tuple(x * k for x in num), tuple(den), p.dead_s)
        s = C.stable(q, c, held)
        around.append(
            {
                "gain": k,
                "stable": s,
                "phase_margin_deg": C.margins(q, c, held)["phase_margin_deg"] if s else None,
            }
        )
    if a.target == 0:
        raise ValueError("the target must not be zero")
    end = a.end_s or max(12 / a.crossover_hz, 40 * ts)
    if end / ts > 40_000:
        raise ValueError(
            f"at {a.sample_hz:g} readings per second the course can last at most "
            f"{40_000 * ts:.3g} s: lower the rate or the length"
        )
    run = C.course(p, c, ts, end, target=a.target, limit=a.limit, push=a.push)
    f = C.facts(run, a.target, True)
    every = max(1, len(run["t"]) // 500)
    w = (
        np.geomspace(a.crossover_hz / 100, min(a.crossover_hz * 100, a.sample_hz / 2), 160)
        * 2
        * np.pi
    )
    g = p.at(w) * np.exp(-1j * w * held) * c.at(w)
    top = max(abs(x) for x in run["u"])
    data = {
        "gains": {"kp": c.kp, "ki": c.ki, "kd": c.kd, "filter_s": c.filter_s},
        "kind": "PID" if c.kd else "PI" if c.ki else "P",
        "exact": info["exact"],
        "margins": m,
        "stable": ok,
        "around": around,
        "facts": f,
        "limited": bool(a.limit and top >= a.limit * 0.999),
        "output_most": top,
        "runs_away": run["runs_away"],
        "end_s": end,
        "plant": {"num": num, "den": den, "dead_s": p.dead_s, "delay_of_sampling_s": held},
        "course": {"t": run["t"][::every], "y": run["y"][::every], "u": run["u"][::every]},
        "bode": {
            "hz": w / (2 * np.pi),
            "db": 20 * np.log10(np.abs(g)),
            "phase": np.degrees(np.unwrap(np.angle(g))),
        },
        "code": C.code(c, ts, a.limit),
        "assumed": [
            "the plant is linear: play, dry friction and elastic parts are not in the model",
            "sampling costs one and a half samples of time: holding, and one sample to compute",
        ],
    }
    steady = all(x["stable"] for x in around)
    text = (
        f"{data['kind']} controller: kp {c.kp:.4g}"
        + (f", ki {c.ki:.4g}" if c.ki else "")
        + (f", kd {c.kd:.4g} (filter {c.filter_s * 1000:.3g} ms)" if c.kd else "")
        + f". Phase margin {m['phase_margin_deg'] or 0:.0f}°"
        + (f", gain margin {m['gain_margin_db']:.1f} dB" if m["gain_margin_db"] else "")
        + (", stable. " if ok else ", NOT stable. ")
    )
    if f["overshoot"] is not None:
        text += f"Step: overshoot {f['overshoot']:.0%}" + (
            f", settled after {f['settling_s']:.3g} s. "
            if f["settling_s"] is not None
            else ", not settled within half the course. "
        )
    text += f"With a plant {a.vary:g} times stronger or weaker it " + (
        "stays stable." if steady else "does NOT stay stable."
    )
    if data["limited"]:
        text += " The output reaches its limit."
    return data, text


class FeedbackArgs(Args):
    """State feedback u = −K·x (LQR). Matrices as text, rows separated by semicolons."""

    a: str = Field(
        "0 1; 19.62 0", max_length=2000, description="how the states change by themselves"
    )
    b: str = Field("0; 4", max_length=2000, description="what the inputs do")
    q: str = Field("10 1", max_length=2000, description="weight of each state (or a full matrix)")
    r: str = Field("1", max_length=2000, description="weight of each input (or a full matrix)")
    start: str = Field("0.1 0", max_length=300, description="states at the start")
    end_s: Num = _f(1e-3, 1e5, 4.0)


def _matrix(text: str, what: str) -> Any:
    import numpy as np

    rows = [_numbers(r, what, 12) for r in re.split(r"[;\n]", text) if r.strip()]
    if not rows or len(rows) > 12 or len({len(r) for r in rows}) != 1:
        raise ValueError(f"{what}: every row needs the same count of numbers, at most 12 rows")
    return np.array(rows)


def _feedback(x: FeedbackArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.systems import control as C

    a, b, q, r = (_matrix(v, k) for k, v in (("a", x.a), ("b", x.b), ("q", x.q), ("r", x.r)))
    q = np.diag(q[0]) if q.shape[0] == 1 else q
    r = np.diag(r[0]) if r.shape[0] == 1 else r
    out = C.lqr(a, b, q, r)
    x0 = np.array(_numbers(x.start, "start"))
    if len(x0) != len(a):
        raise ValueError(f"start needs {len(a)} numbers")
    run = C.free(a, b, np.array(out["k"]), x0, x.end_s)
    before = np.linalg.eigvals(a)
    data = {
        **out,
        "open_poles": [[z.real, z.imag] for z in before],
        "open_stable": bool(before.real.max() < 0),
        "course": run,
        "names": [f"x{i + 1}" for i in range(len(a))],
    }
    k = "; ".join(" ".join(f"{v:.4g}" for v in row) for row in out["k"])
    text = (
        f"K = [{k}]. Without control the system is "
        f"{'stable' if data['open_stable'] else 'unstable'}"
        + (
            f"; with it the slowest part fades with {-max(p[0] for p in out['poles']):.3g} per "
            "second. "
            if out["stable"]
            else "; with it a part is still NOT damped: give that state a weight in Q. "
        )
        + f"Riccati equation solved to {out['residual']:.1e}."
    )
    return data, text


# ---- power


class PowerArgs(Args):
    """Loads of a machine, its battery, main wire and fuse."""

    loads: Text = Field(
        "drives, 40, 0.5, 160, 0.9; computer, 6, 1, 10, 0.9; sensors, 2, 1, 2, 0.85",
        description="one per line or semicolon: name, watts when on, share of the time, "
        "peak watts, efficiency of its converter",
    )
    volts: Num = _f(1, 1000, 24.0)
    hours: Num = _f(0.01, 2000, 2.0, "wanted running time")
    cell: Literal[
        "energy_18650", "power_18650", "energy_21700", "power_21700", "lfp_26650", "lightest"
    ] = "lightest"
    reserve: Num = _f(0, 0.8, 0.2, "share of the charge left at the end")
    lowest_v: Num | None = _f(0.5, 1000, None, "lowest voltage the loads take")
    highest_v: Num | None = _f(0.5, 1000, None, "highest voltage the loads take")
    wire_m: Num = _f(0.01, 500, 1.0, "length of the main wire, one way")
    drop_pct: Num = _f(0.1, 20, 2.0)
    ambient_c: Num = _f(-20, 50, 25.0)


def _power(a: PowerArgs) -> tuple[dict[str, Any], str]:
    from vector.systems import power as P

    loads: list[dict[str, float | str]] = []
    for r in _rows(a.loads, "loads"):
        if len(r) < 2 or not r[0]:
            raise ValueError("loads: every line needs a name and its watts")
        w = _num(r[1], f"watts of {r[0]}", 0, 1e6)
        loads.append(
            {
                "name": r[0],
                "watts": w,
                "share": _at(r, 2, "share of the time", 1.0, 0, 1),
                "peak_watts": _at(r, 3, "peak watts", w, 0, 1e6),
                "efficiency": _at(r, 4, "efficiency", 1.0, 0.05, 1),
            }
        )
    if not loads:
        raise ValueError("loads: give at least one")
    use = P.budget(loads)
    if use["mean_w"] <= 0:
        raise ValueError("the loads take no power")
    window = None
    if a.lowest_v is not None or a.highest_v is not None:
        window = (a.lowest_v or 0.0, a.highest_v or 1e9)
    tried, why = [], ""
    for c in P.CELLS if a.cell == "lightest" else (P.BY_KEY[a.cell],):
        try:
            tried.append(
                P.pack(
                    a.volts,
                    use["mean_w"],
                    use["peak_w"],
                    a.hours,
                    cell=c,
                    reserve=a.reserve,
                    ambient_c=a.ambient_c,
                    window=window,
                )
            )
        except ValueError as exc:
            why = str(exc)
    if not tried:
        raise ValueError(why)
    best = min(tried, key=lambda x: x["kg"])
    amps = use["mean_w"] / best["volts"]
    line = P.wire(
        max(best["peak_a"], amps),
        best["volts"],
        a.wire_m,
        drop_pct=a.drop_pct,
        ambient_c=a.ambient_c,
    )
    hot = best["course"]["temp_end"]
    data = {
        "budget": use,
        "battery": best,
        "wire": line,
        "others": [
            {k: x[k] for k in ("cell_name", "series", "parallel", "kg", "hours", "wh")}
            for x in tried
            if x is not best
        ],
        "assumed": [
            "typical cells of their size, not a maker's data sheet",
            "all peaks may come together, also with only the reserve left",
        ],
    }
    text = (
        f"{use['mean_w']:.3g} W on average, up to {use['peak_w']:.3g} W. Battery: "
        f"{best['series']} in "
        f"a row × {best['parallel']} side by side, {best['cell_name']}, {best['volts']:.3g} V, "
        f"{best['wh']:.3g} Wh, {best['kg']:.2g} kg: {best['hours_with_reserve']:.2g} h with "
        f"{a.reserve:.0%} left, {best['peak_a']:.3g} A at the peak of "
        f"{best['peak_allowed_a']:.3g} A "
        f"allowed, {hot:.0f} °C at the end. Main wire {line['mm2']:g} mm², "
        f"fuse {line['fuse_a']:g} A."
    )
    return data, text


# ---- heat


class HeatArgs(Args):
    """Parts that make, store and pass on heat."""

    parts: Text = Field(
        "winding, 12, 40, 120, 0.5, 20; housing, 0, 250, 70; driver, 4, 30, 85; frame, 0, 900",
        description="one per line or semicolon: name, watts, J/K, greatest °C, share of the time "
        "on, length of one on-off cycle in s",
    )
    links: Text = Field(
        "winding, housing, 0.8; housing, frame, 1.5; driver, frame, 0.9; frame, air, surface "
        "0.12 0.2 0.9",
        description="one per line or semicolon: from, to, W/K; to the air also: surface <m²> "
        "<height m> <emissivity> <air speed m/s>",
    )
    air_c: Num = _f(-60, 80, 25.0)
    end_s: Num | None = _f(1, 1e7, None, "length of the course")


def _heat(a: HeatArgs) -> tuple[dict[str, Any], str]:
    from vector.systems import heat as H

    parts, links = [], []
    for r in _rows(a.parts, "parts", 30):
        parts.append(
            H.Part(
                r[0],
                _at(r, 1, f"watts of {r[0]}", 0, 0, 1e7),
                _at(r, 2, f"heat capacity of {r[0]}", 0, 0, 1e10),
                _at(r, 3, f"limit of {r[0]}", 0, -60, 3000) if len(r) > 3 and r[3] else None,
                _at(r, 4, f"share of {r[0]}", 1, 0, 1),
                _at(r, 5, "cycle", 0, 0, 1e7),
            )
        )
    for r in _rows(a.links, "links", 60):
        if len(r) < 3:
            raise ValueError("links: every line needs from, to and W/K or a surface")
        if r[2].lower().startswith("surface"):
            v = (
                _numbers(r[2][7:], f"surface of {r[0]}", 4)
                + [0.1, 0.0, 0.0][len(r[2].split()) - 2 :]
            )
            area, high, eps, wind = v[:4]
            if not (
                0 < area <= 1e4 and 0.001 <= high <= 100 and 0 <= eps <= 1 and 0 <= wind <= 100
            ):
                raise ValueError(f"surface of {r[0]}: area, height, emissivity 0 to 1, air speed")
            links.append(H.Link(r[0], r[1], 0, area, high, eps, wind))
        else:
            links.append(H.Link(r[0], r[1], _num(r[2], f"link {r[0]} – {r[1]}", 0, 1e9)))
    if not parts:
        raise ValueError("parts: give at least one")
    net = H.Net(parts, links, a.air_c)
    s = H.steady(net)
    out = []
    run: dict[str, Any] | None = None
    if any(p.j_per_k > 0 for p in parts):
        cap = sum(p.j_per_k for p in parts)
        rise = max(max(s["temps"]) - a.air_c, 1e-6)
        end = a.end_s or min(max(6 * cap * rise / max(s["watts"], 1e-9) * 0.7, 60.0), 1e7)
        if any(p.period_s and p.share < 1 for p in parts) and a.end_s is None:
            end = min(end, 2500 * min(p.period_s for p in parts if p.period_s and p.share < 1))
        run = H.course(net, end)
    for i, p in enumerate(parts):
        most = max(float(s["temps"][i]), float(run["most"][i]) if run else -1e9)
        out.append(
            {
                "name": p.name,
                "steady_c": s["temps"][i],
                "most_c": most,
                "limit_c": p.limit_c,
                "ok": p.limit_c is None or most <= p.limit_c,
                "spare_k": None if p.limit_c is None else p.limit_c - most,
            }
        )
    data = {
        "parts": out,
        "flows": s["flows"],
        "watts": s["watts"],
        "course": run,
        "ok": all(x["ok"] for x in out),
        "assumed": [
            "each part has one temperature",
            "still air around the machine unless an air speed is given",
        ],
    }
    hot = max(out, key=lambda x: x["most_c"])
    over = [x["name"] for x in out if not x["ok"]]
    text = f"{s['watts']:.3g} W of heat. Hottest: {hot['name']} with {hot['most_c']:.0f} °C. " + (
        f"Above the limit: {', '.join(over)}."
        if over
        else "Every limit is kept."
        if any(x["limit_c"] is not None for x in out)
        else "No limits were given."
    )
    return data, text


# ---- failures


class FailuresArgs(Args):
    """Failure modes and effects of a machine's parts."""

    parts: Text = Field(
        "shoulder motor, motor; gearbox, gearbox; holding brake, brake; arm, structure; "
        "battery, battery; controller, controller; encoder, sensor; emergency stop, "
        "emergency_stop",
        description="one per line or semicolon: name, kind (motor, gearbox, brake, bearing, "
        "structure, battery, wiring, controller, sensor, gripper, software, emergency_stop)",
    )
    own: Text = Field(
        "",
        description="own rows: part, failure, effect, cause, severity, occurrence, "
        "detection (1 to 10), action",
    )


def _failures(a: FailuresArgs) -> tuple[dict[str, Any], str]:
    from vector.systems import safety as S

    parts = []
    for r in _rows(a.parts, "parts"):
        if len(r) < 2:
            raise ValueError("parts: every line needs a name and its kind")
        parts.append((r[0], r[1].replace(" ", "_").lower()))
    own = []
    for r in _rows(a.own, "own rows"):
        if len(r) < 7:
            raise ValueError("own rows: part, failure, effect, cause and three numbers 1 to 10")
        s, o, d = (round(_num(x, "severity, occurrence, detection", 1, 10)) for x in r[4:7])
        own.append(
            {
                "part": r[0],
                "mode": r[1],
                "effect": r[2],
                "cause": r[3],
                "severity": s,
                "occurrence": o,
                "detection": d,
                "action": r[7] if len(r) > 7 else "",
            }
        )
    rows = S.fmea(parts, own)
    if not rows:
        raise ValueError("give at least one part")
    count = {k: sum(r["priority"] == k for r in rows) for k in ("high", "medium", "low")}
    data = {
        "rows": rows,
        "count": count,
        "rpn_most": max(r["rpn"] for r in rows),
        "assumed": [
            "severity, occurrence and detection are usual starting values: set your own for the "
            "real machine",
            "priority follows an own rule (severity first); it is not the AIAG & VDA table",
        ],
    }
    top = rows[0]
    text = (
        f"{len(rows)} failure modes: {count['high']} high, {count['medium']} medium, "
        f"{count['low']} "
        f"low priority. First: {top['part']}, {top['mode']} ({top['effect']}): {top['action']}."
    )
    return data, text


class FaultsArgs(Args):
    """Fault tree: how likely a top event is."""

    tree: str = Field(
        "(motor_brake and gravity_load) or 2of(encoder_a, encoder_b, encoder_c) or "
        "(stop_button and watchdog)",
        max_length=4000,
        description="events joined with and, or, 2of(a, b, c) and brackets",
    )
    events: Text = Field(
        "motor_brake, 0.001; gravity_load, 0.5; encoder_a, 0.01; encoder_b, 0.01; "
        "encoder_c, 0.01; stop_button, 0.002; watchdog, 0.01",
        description="one per line or semicolon: event, probability",
    )


def _faults(a: FaultsArgs) -> tuple[dict[str, Any], str]:
    from vector.systems import safety as S

    p = {}
    for r in _rows(a.events, "events", 80):
        if len(r) != 2:
            raise ValueError("events: every line needs a name and a probability")
        p[r[0]] = _num(r[1], f"probability of {r[0]}", 0, 1)
    d = S.tree(a.tree, p)
    d["assumed"] = [
        "the events do not depend on each other; common causes need an event of their own"
    ]
    one = d["single"]
    text = (
        f"The top event has a probability of {d['top']:.3g}. {d['cut_count']} smallest "
        f"combinations "
        "lead to it"
        + (
            f"; {len(one)} of them a single event: {', '.join(one[:6])}"
            if one
            else "; no single event is enough"
        )
        + f". Greatest share: {d['events'][0]['event']}."
    )
    return d, text


class ReliabilityArgs(Args):
    """Chance that a machine works through its mission."""

    blocks: Text = Field(
        "motor, 5; gearbox, 3; driver, 8; controller, 4; encoder, 10, 1, 2; battery, 12",
        description="one per line or semicolon: name, failures per million hours, how many "
        "are needed, of how many",
    )
    hours: Num = _f(0.01, 1e7, 2000.0)


def _reliability(a: ReliabilityArgs) -> tuple[dict[str, Any], str]:
    from vector.systems import safety as S

    blocks = []
    for r in _rows(a.blocks, "blocks"):
        if len(r) < 2:
            raise ValueError("blocks: every line needs a name and a failure rate")
        k = round(_at(r, 2, "how many are needed", 1, 1, 50))
        n = round(_at(r, 3, "of how many", k, 1, 50))
        if k > n:
            raise ValueError(f"{r[0]}: {k} of {n} is not possible")
        blocks.append(
            {"name": r[0], "per_million_h": _num(r[1], f"rate of {r[0]}", 0, 1e6), "k": k, "n": n}
        )
    if not blocks:
        raise ValueError("blocks: give at least one")
    d = S.survival(blocks, a.hours)
    weak = min(d["blocks"], key=lambda x: x["survives"])
    d["assumed"] = [
        "constant failure rates: no early failures and no wear",
        "no repair",
        "rates are what you enter; the examples are only typical sizes",
    ]
    life = d["mean_life_h"]
    text = (
        f"{d['survives']:.2%} chance to work through {a.hours:g} h"
        + (f"; mean life {life:.3g} h" if math.isfinite(life) else "")
        + f". Weakest: {weak['name']} ({weak['survives']:.2%})."
    )
    return d, text


class StopArgs(Args):
    """Stopping way and the logic of the emergency stop."""

    speed: Num = _f(0, 1e4, 1.0, "speed at the moment of danger, m/s (or rad/s)")
    brake: Num = _f(1e-3, 1e5, 4.0, "deceleration, m/s² (or rad/s²)")
    delays_ms: str = Field(
        "30, 20, 50", max_length=200, description="detection, calculation, brake closing"
    )
    allowed: Num | None = _f(0, 1e4, None, "greatest way allowed")
    states: Text = Field(
        "off, enable, ready; ready, start, moving; moving, done, ready; moving, fault, stopped; "
        "moving, stop, stopped; ready, fault, stopped; ready, stop, stopped; off, fault, off; "
        "off, stop, off; stopped, reset, ready",
        description="one per line or semicolon: state, event, next state",
    )
    start: str = Field("off", max_length=40)
    safe: str = Field("off, stopped", max_length=400, description="safe states")
    faults: str = Field(
        "fault, stop", max_length=400, description="events that must lead to a safe state"
    )


def _stop(a: StopArgs) -> tuple[dict[str, Any], str]:
    from vector.systems import safety as S

    delays = [_num(str(x), "delay", 0, 1e6) / 1000 for x in _numbers(a.delays_ms, "delays")]
    way = S.stop(a.speed, a.brake, delays)
    moves = []
    for r in _rows(a.states, "states", 200):
        if len(r) != 3 or not all(r):
            raise ValueError("states: every line needs a state, an event and the next state")
        moves.append((r[0], r[1], r[2]))
    names = list(dict.fromkeys([x for m in moves for x in (m[0], m[2])]))
    safe, faults = ([x.strip() for x in t.split(",") if x.strip()] for t in (a.safe, a.faults))
    logic = S.machine(names, moves, a.start, safe, faults)
    n = 60
    late = way["delay_s"]
    ts = [i / n * way["stop_s"] for i in range(n + 1)]
    v = [a.speed if t <= late else max(0.0, a.speed - a.brake * (t - late)) for t in ts]
    data = {
        **way,
        "allowed": a.allowed,
        "within": None if a.allowed is None else way["way"] <= a.allowed,
        "logic": logic,
        "states": names,
        "safe": safe,
        "moves": [list(m) for m in moves],
        "course": {"t": ts, "v": v},
        "assumed": ["the brake acts evenly", "the logic is checked as written; the wiring is not"],
    }
    text = (
        f"Stops after {way['stop_s']:.3g} s and {way['way']:.3g} (m or rad), "
        f"{way['way_delay']:.3g} of it before the brake acts. "
    )
    if a.allowed is not None:
        text += "Within the allowed way. " if data["within"] else "FURTHER than allowed. "
    text += (
        f"Stop logic: {logic['checked']} cases of fault and state all end safely."
        if logic["ok"]
        else "Stop logic has gaps: " + "; ".join(logic["problems"][:6]) + "."
    )
    return data, text


_TOOLS: list[tuple[str, str, str, type[Args], Model, float]] = [
    (
        "control",
        "Control loop",
        "PID controller for an axis, a motor or any transfer function: gains "
        "for a wanted speed and phase margin, margins, step and disturbance with sampling and "
        "limits, C code.",
        ControlArgs,
        _control,
        45.0,
    ),
    (
        "feedback",
        "State feedback (LQR)",
        "Optimal state feedback of a linear system: gains, poles, course from a start position.",
        FeedbackArgs,
        _feedback,
        30.0,
    ),
    (
        "power",
        "Battery and power budget",
        "Power budget of the loads, smallest battery pack for a "
        "running time and peak, voltage, current and temperature in time, protection limits, "
        "wire and fuse.",
        PowerArgs,
        _power,
        60.0,
    ),
    (
        "heat",
        "Heat in a machine",
        "Temperatures of parts that make, store and pass on heat, steady and "
        "in time, against their limits.",
        HeatArgs,
        _heat,
        60.0,
    ),
    (
        "failures",
        "Failure analysis (FMEA)",
        "Failure modes of a machine's parts with effect, cause, "
        "rating and action, most urgent first.",
        FailuresArgs,
        _failures,
        15.0,
    ),
    (
        "faults",
        "Fault tree",
        "Exact probability of a top event, smallest combinations that cause it "
        "and the share of each event.",
        FaultsArgs,
        _faults,
        30.0,
    ),
    (
        "reliability",
        "Reliability",
        "Chance that a machine with spare parts works through a time, mean life, weakest part.",
        ReliabilityArgs,
        _reliability,
        30.0,
    ),
    (
        "stop",
        "Emergency stop",
        "Stopping time and way with all delays, and a check that every fault "
        "leads to a safe state.",
        StopArgs,
        _stop,
        15.0,
    ),
]

#: arguments of each tool, for the REST route
ARGS: dict[str, type[Args]] = {key: args for key, _, _, args, _, _ in _TOOLS}


def _scope(_a: Any, _ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [(CAP, None)]


def system_tools() -> list[Tool]:
    return [
        Tool(
            define(
                id=f"system.{key}",
                name=name,
                category="engineering",
                description=description,
                input_model=args,
                output_model=SensorOut,
                capabilities=(CAP,),
                risk=0,
                side_effect="none",
                status="implemented",
                timeout_s=limit,
                version="0.1.1",
                limits=Limits(max_output_bytes=2_000_000),
                documentation="Pure computation; methods, checks and limits in docs/systems.md.",
            ),
            args,
            SensorOut,
            handler(f"system.{key}", fn, limit, NOTE),
            _scope,
            _sources,
            _health,
        )
        for key, name, description, args, fn, limit in _TOOLS
    ]
