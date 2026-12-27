"""Failure analysis: FMEA, fault trees, reliability, and stop logic."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from vector.kernel import budget

# ---- FMEA

#: usual failures of generic parts: mode, effect, cause, severity, occurrence, detection, action
MODES: dict[str, list[tuple[str, str, str, int, int, int, str]]] = {
    "motor": [
        (
            "winding overheats",
            "loses torque, then burns out",
            "overload, poor cooling",
            7,
            4,
            4,
            "watch winding temperature and RMS current; limit the current",
        ),
        (
            "runs away",
            "arm moves without being told",
            "encoder or driver fault",
            9,
            2,
            5,
            "limit speed in the driver; check the encoder against a second source; safe torque off",
        ),
    ],
    "gearbox": [
        (
            "tooth breaks",
            "axis drops its load",
            "peak torque, fatigue",
            8,
            3,
            6,
            "brake on the load side; safety on bending of 1.4 or more; inspect by running hours",
        ),
        (
            "play grows",
            "loses accuracy",
            "wear, lost lubricant",
            4,
            5,
            5,
            "measure play at every service",
        ),
    ],
    "brake": [
        (
            "does not hold",
            "axis drops when the power is off",
            "worn or oily lining",
            9,
            3,
            4,
            "test holding torque at every start",
        ),
    ],
    "bearing": [
        (
            "seizes or runs rough",
            "axis stops, load on the motor",
            "fatigue, dirt",
            6,
            3,
            5,
            "check L10 life; seal; listen to vibration",
        ),
    ],
    "structure": [
        (
            "link breaks",
            "load and arm fall",
            "overload, fatigue at a notch",
            9,
            2,
            6,
            "stress analysis with the real load; fillets; inspect welds and screws",
        ),
        (
            "bends too far",
            "misses its position",
            "too thin, load too high",
            4,
            3,
            3,
            "stiffness check",
        ),
    ],
    "battery": [
        (
            "cell overheats and burns",
            "fire, smoke",
            "short circuit, overcharge, damage",
            10,
            2,
            5,
            "protection board, fuse at the pack, temperature sensors, case that lets gas out",
        ),
        (
            "empty without warning",
            "power is lost in a move",
            "ageing, wrong estimate",
            7,
            4,
            3,
            "stop with a reserve left; brakes that close without power",
        ),
    ],
    "wiring": [
        (
            "cable breaks at a joint",
            "axis or sensor dead",
            "bending cycles",
            6,
            5,
            4,
            "cable made for bending, large radius, strain relief",
        ),
        (
            "short circuit",
            "heat, fuse blows",
            "rubbed insulation",
            8,
            3,
            4,
            "fuse for the wire; sleeve at edges",
        ),
    ],
    "controller": [
        (
            "hangs",
            "last command stays",
            "software fault, disturbance",
            9,
            3,
            4,
            "watchdog that takes the torque away; heartbeat to the drives",
        ),
        (
            "loop oscillates",
            "shaking, heat",
            "changed load, wrong gains",
            6,
            3,
            3,
            "phase margin of 45° or more over the whole load range",
        ),
    ],
    "sensor": [
        (
            "reads wrong",
            "position is false",
            "slipped disc, disturbance",
            8,
            3,
            5,
            "second encoder on the load side; check for plausible speed",
        ),
        ("no signal", "axis is blind", "broken cable", 7, 4, 2, "signal supervision, stop at once"),
    ],
    "gripper": [
        (
            "lets go",
            "load falls",
            "power or pressure lost, dirt",
            8,
            4,
            4,
            "gripper that holds without power; check the grip before lifting",
        ),
    ],
    "software": [
        (
            "wrong limits after an update",
            "moves too far or too fast",
            "missing test",
            8,
            3,
            5,
            "limits in the drive as well as in the program; test on a simulator first",
        ),
    ],
    "emergency_stop": [
        (
            "does not act",
            "machine cannot be stopped",
            "single fault in its circuit",
            10,
            2,
            6,
            "two channels with monitoring; test before each use",
        ),
    ],
}


def rank(s: int, o: int, d: int) -> str:
    """How urgent: a dangerous failure is never low, whatever its product is."""
    rpn = s * o * d
    if rpn >= 200 or (s >= 9 and o >= 4) or (s >= 9 and o * d >= 18):
        return "high"
    if rpn >= 100 or s >= 9 or (s >= 7 and o >= 4):
        return "medium"
    return "low"


def fmea(parts: list[tuple[str, str]], extra: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rows for named parts (name, kind) and own rows, worst first."""
    rows: list[dict[str, Any]] = []
    for name, kind in parts:
        if kind not in MODES:
            raise ValueError(f"no usual failures for {kind!r}; there are: {', '.join(MODES)}")
        for mode, effect, cause, s, o, d, act in MODES[kind]:
            rows.append(
                {
                    "part": name,
                    "mode": mode,
                    "effect": effect,
                    "cause": cause,
                    "severity": s,
                    "occurrence": o,
                    "detection": d,
                    "action": act,
                    "typical": True,
                }
            )
    rows += [{**x, "typical": False} for x in extra]
    for r in rows:
        r["rpn"] = r["severity"] * r["occurrence"] * r["detection"]
        r["priority"] = rank(r["severity"], r["occurrence"], r["detection"])
    order = {"high": 0, "medium": 1, "low": 2}
    rows.sort(key=lambda r: (order[r["priority"]], -r["rpn"], -r["severity"], r["part"]))
    return rows


# ---- fault trees

_TOKEN = re.compile(r"\s*(?:([A-Za-z_]\w*)|(\d+)|(.))")


@dataclass(frozen=True)
class Gate:
    kind: str  # event, and, or, vote
    items: tuple[Any, ...]
    k: int = 0


def parse(text: str) -> Gate:
    """``(pump and valve) or 2of(s1, s2, s3)``"""
    if len(text) > 4000:
        raise ValueError("the tree is too long")
    if text.count("(") > 60:
        raise ValueError("the tree has too many brackets")
    tokens = [m[1] or m[2] or m[3] for m in _TOKEN.finditer(text) if m[0].strip()]
    pos = 0

    def peek() -> str:
        return tokens[pos] if pos < len(tokens) else ""

    def take(want: str = "") -> str:
        nonlocal pos
        t = peek()
        if not t or (want and t != want):
            raise ValueError(
                f"the tree cannot be read at {t or 'its end'!r}"
                + (f": {want!r} is missing" if want else "")
            )
        pos += 1
        return t

    def joined(word: str, inner: Any) -> Gate:
        got = [inner()]
        while peek().lower() == word:
            take()
            got.append(inner())
        return got[0] if len(got) == 1 else Gate(word, tuple(got))

    def expr() -> Gate:
        return joined("or", lambda: joined("and", atom))

    def atom() -> Gate:
        t = take()
        if t == "(":
            g = expr()
            take(")")
            return g
        if t.isdigit() and peek().lower() == "of":
            take()
            take("(")
            got = [expr()]
            while peek() == ",":
                take()
                got.append(expr())
            take(")")
            if not 1 <= int(t) <= len(got):
                raise ValueError(f"{t} of {len(got)} is not possible")
            return Gate("vote", tuple(got), int(t))
        if re.fullmatch(r"[A-Za-z_]\w*", t) and t.lower() not in ("and", "or", "of"):
            return Gate("event", (t,))
        raise ValueError(f"the tree cannot be read at {t!r}")

    g = expr()
    if pos < len(tokens):
        raise ValueError(f"the tree cannot be read at {tokens[pos]!r}")
    return g


def events(g: Gate) -> list[str]:
    if g.kind == "event":
        return [g.items[0]]
    return sorted({e for x in g.items for e in events(x)})


MANY = "the tree has too many combinations: split it"


def cuts(g: Gate, most: int = 5000) -> list[frozenset[str]]:
    """Smallest groups of events that bring the top event."""
    if g.kind == "event":
        return [frozenset(g.items)]
    parts = [cuts(x, most) for x in g.items]
    # groups that bring j of the parts so far; "or" is one of them, "and" all of them
    need = {"or": 1, "and": len(parts)}.get(g.kind, g.k)
    if math.comb(len(parts), need) > most and len({e for p in parts for c in p for e in c}) > 20:
        raise ValueError(MANY)
    got: list[set[frozenset[str]]] = [{frozenset()}, *(set() for _ in range(need))]
    for i, p in enumerate(parts):
        # j parts are only of use when the rest can still make up the number
        for j in range(min(need, i + 1), max(0, need - len(parts) + i), -1):
            if len(got[j - 1]) * len(p) > 40 * most:
                raise ValueError(MANY)
            got[j] = _small(got[j] | {a | b for a in got[j - 1] for b in p}, most)
    return sorted(got[need], key=lambda c: (len(c), sorted(c)))


def _small(sets: set[frozenset[str]], most: int) -> set[frozenset[str]]:
    out: list[frozenset[str]] = []
    for c in sorted(sets, key=len):
        budget.check()
        if not any(o <= c for o in out):
            out.append(c)
            if len(out) > most:
                raise ValueError(MANY)
    return set(out)


def chance(groups: list[frozenset[str]], p: dict[str, float]) -> float:
    """Exact probability of the top event, events independent; shared events are counted once."""
    memo: dict[frozenset[frozenset[str]], float] = {}
    held = 0

    def go(sets: frozenset[frozenset[str]]) -> float:
        nonlocal held
        if not sets:
            return 0.0
        if frozenset() in sets:
            return 1.0
        if sets in memo:
            return memo[sets]
        budget.check()
        held += len(sets)
        if held > 2_000_000:
            raise ValueError("the tree is too entangled for an exact result: split it")
        count: dict[str, int] = {}
        for c in sets:
            for e in c:
                count[e] = count.get(e, 0) + 1
        e = max(sorted(count), key=lambda x: count[x])
        yes = _small({c - {e} for c in sets}, 10**6)
        no = {c for c in sets if e not in c}
        out = p[e] * go(frozenset(yes)) + (1 - p[e]) * go(frozenset(no))
        memo[sets] = out
        return out

    return go(frozenset(groups))


def tree(text: str, p: dict[str, float]) -> dict[str, Any]:
    g = parse(text)
    names = events(g)
    lack = [e for e in names if e not in p]
    if lack:
        raise ValueError(f"{lack[0]} has no probability")
    groups = cuts(g)
    top = chance(groups, p)
    rows: list[dict[str, Any]] = []
    for e in names:
        up, down = chance(groups, {**p, e: 1.0}), chance(groups, {**p, e: 0.0})
        rows.append(
            {
                "event": e,
                "p": p[e],
                "birnbaum": up - down,
                "share": 1 - down / top if top > 0 else 0.0,
            }
        )
    rows.sort(key=lambda r: -float(r["share"]))
    return {
        "top": top,
        "cuts": [{"events": sorted(c), "p": math.prod(p[e] for e in c)} for c in groups[:200]],
        "cut_count": len(groups),
        "single": [sorted(c)[0] for c in groups if len(c) == 1],
        "events": rows,
    }


# ---- reliability


def survival(blocks: list[dict[str, Any]], hours: float) -> dict[str, Any]:
    """Blocks in a row; each is ``k`` needed of ``n`` equal parts with a constant failure rate
    (per million hours) that start new and are not repaired."""

    def alive(t: float) -> tuple[float, list[float]]:
        each = []
        for b in blocks:
            r = math.exp(-float(b["per_million_h"]) * 1e-6 * t)
            n, k = int(b["n"]), int(b["k"])
            each.append(sum(math.comb(n, i) * r**i * (1 - r) ** (n - i) for i in range(k, n + 1)))
        return math.prod(each), each

    total, each = alive(hours)
    series = sum(b["per_million_h"] for b in blocks if b["n"] == b["k"] == 1)
    # mean life: closed form for a pure row, else the area under the curve
    if all(b["n"] == b["k"] for b in blocks):
        rate = sum(b["per_million_h"] * b["n"] for b in blocks) * 1e-6
        mean = 1 / rate if rate else math.inf
    else:
        mean = _area(lambda t: alive(t)[0])
    ends = [i / 60 * 2 * min(mean, 1e9) for i in range(61)]
    return {
        "survives": total,
        "blocks": [{"name": b["name"], "survives": r} for b, r in zip(blocks, each, strict=True)],
        "mean_life_h": mean,
        "single_rate": series,
        "curve": {"t": ends, "r": [alive(t)[0] for t in ends]},
    }


def _area(f: Any) -> float:
    """∫₀^∞ f dt for a falling curve from 1 to 0."""
    hi = 1.0
    while f(hi) > 1e-10 and hi < 1e15:
        hi *= 2
    # t = hi·x³ puts points where the curve starts
    n = 4000
    h = 1 / n
    total = 0.0
    for i in range(n + 1):
        budget.check()
        x = i * h
        w = 1 if i in (0, n) else 4 if i % 2 else 2
        total += w * f(hi * x**3) * 3 * hi * x * x
    return total * h / 3


# ---- stopping


def stop(speed: float, brake: float, delays_s: list[float]) -> dict[str, float]:
    """Way and time from the first sign to standstill: the machine runs on during the delays, then
    brakes evenly (any units: m and m/s², or rad and rad/s²)."""
    if speed < 0 or brake <= 0 or any(d < 0 for d in delays_s):
        raise ValueError("speed and delays cannot be negative and the brake must act")
    late = sum(delays_s)
    return {
        "delay_s": late,
        "stop_s": late + speed / brake,
        "way": speed * late + speed**2 / (2 * brake),
        "way_delay": speed * late,
    }


def machine(
    states: list[str],
    moves: list[tuple[str, str, str]],
    start: str,
    safe: list[str],
    faults: list[str],
) -> dict[str, Any]:
    """Check stop logic: every fault must lead to a safe state from everywhere, and no fault may
    leave a safe state. With nothing to check it does not count as good."""
    known = set(states)
    for a, _e, b in moves:
        if a not in known or b not in known:
            raise ValueError(f"{(a if a not in known else b)!r} is no state")
    for x in (start, *safe):
        if x not in known:
            raise ValueError(f"{x!r} is no state")
    table: dict[tuple[str, str], str] = {}
    problems = []
    for a, e, b in moves:
        if (a, e) in table and table[a, e] != b:
            problems.append(f"in {a}, {e} leads to {table[a, e]} and to {b}")
        table[a, e] = b
    seen, todo = {start}, [start]
    while todo:
        x = todo.pop()
        for (a, _e), b in table.items():
            if a == x and b not in seen:
                seen.add(b)
                todo.append(b)
    for s in states:
        if s not in seen:
            problems.append(f"{s} is never reached")
        elif s not in safe:
            for f in faults:
                if table.get((s, f)) not in safe:
                    problems.append(f"in {s}, {f} does not lead to a safe state")
    for s in safe:
        for f in faults:
            if table.get((s, f), s) not in safe:
                problems.append(f"{f} leaves the safe state {s}")
    checked = len([s for s in seen if s not in safe]) * len(faults)
    if not checked:
        problems.append(
            "nothing was checked: "
            + ("no fault is named" if not faults else "no state but safe ones is reached")
        )
    return {
        "reached": sorted(seen),
        "problems": problems,
        "ok": not problems,
        "checked": checked,
    }
