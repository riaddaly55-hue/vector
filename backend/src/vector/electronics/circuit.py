"""Circuits as short text: one part per line, checked, and turned into a deck for ngspice.

    V1 in 0 12
    R1 in out 1k 0.25
    C1 out 0 100n

Nothing of the request reaches ngspice as text: names and nodes are numbered again, values are
numbers, models come from ``MODELS``.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

GROUND = {"0", "gnd", "ground", "vss"}
_NODE = re.compile(r"^[A-Za-z0-9_+\-]{1,16}$")
_NAME = re.compile(r"^[RCLVIDQMSU][A-Za-z0-9_]{1,11}$")
_NUMBER = re.compile(
    r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)(meg|[pnuµμmkMG])?(ohm|Ω|F|H|V|A|W|Hz|s)?$"
)
_FACTOR = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3, "k": 1e3, "M": 1e6,
           "meg": 1e6, "G": 1e9}  # fmt: skip
MOST = 60
SLOPE = 0.5  # V/µs per MHz of an operational amplifier: usual for general types

# typical values from data sheets, not of a measured part: kind, model, limits (V, A, W)
MODELS: dict[str, tuple[str, str, dict[str, float]]] = {
    "1n4148": ("D", "D(IS=2.52n RS=0.568 N=1.752 CJO=4p M=0.4 TT=20n BV=100 IBV=100u)",
               {"v": 100, "a": 0.2, "w": 0.5}),
    "1n4007": ("D", "D(IS=7.03n RS=0.034 N=1.81 CJO=10p M=0.44 TT=5u BV=1000 IBV=5u)",
               {"v": 1000, "a": 1.0, "w": 3.0}),
    "1n5819": ("D", "D(IS=390n RS=0.115 N=1.0 CJO=203p M=0.43 TT=5n BV=40 IBV=10m)",
               {"v": 40, "a": 1.0, "w": 1.25}),
    "mbr1045": ("D", "D(IS=5u RS=0.012 N=1.05 CJO=900p M=0.45 TT=5n BV=45 IBV=1m)",
                {"v": 45, "a": 10.0, "w": 20.0}),
    "led_red": ("D", "D(IS=9.3e-21 RS=4 N=1.65 CJO=30p BV=5 IBV=10u)",
                {"v": 5, "a": 0.02, "w": 0.06}),
    "led_white": ("D", "D(IS=1e-27 RS=6 N=1.95 CJO=50p BV=5 IBV=10u)",
                  {"v": 5, "a": 0.02, "w": 0.08}),
    "zener5v1": ("D", "D(IS=1n RS=1 N=1.6 CJO=100p BV=5.1 IBV=20m)", {"v": 6, "a": 0.1, "w": 0.5}),
    "2n3904": ("Q", "NPN(IS=6.734f BF=300 VAF=74 IKF=66.8m ISE=6.734f NE=1.26 BR=0.74 RC=1 "
               "CJC=3.6p CJE=4.5p TF=301p TR=240n)", {"v": 40, "a": 0.2, "w": 0.6}),
    "2n3906": ("Q", "PNP(IS=1.41f BF=180 VAF=18.7 IKF=80m ISE=0 BR=4.98 RC=2.5 CJC=9.7p "
               "CJE=8.1p TF=412p TR=30n)", {"v": 40, "a": 0.2, "w": 0.6}),
    "nmos_logic": ("M", "NMOS(LEVEL=1 VTO=1.8 KP=60 LAMBDA=0.005 RD=9m RS=5m CGSO=0 CGDO=0)",
                   {"v": 55, "a": 30.0, "w": 60.0}),
    "pmos_logic": ("M", "PMOS(LEVEL=1 VTO=-1.8 KP=30 LAMBDA=0.005 RD=20m RS=10m)",
                   {"v": 55, "a": 20.0, "w": 60.0}),
}  # fmt: skip
SHAPES = ("sine", "pulse", "step")


class CircuitError(ValueError):
    """A line that cannot be read, or a circuit that cannot work."""


@dataclass(frozen=True)
class Part:
    name: str
    kind: str  # first letter
    nodes: tuple[str, ...]
    value: float = 0.0
    model: str = ""
    wave: tuple[Any, ...] = ()  # sources: shape and its numbers; switches: Hz, duty
    limit: float | None = None  # W, V or A given for this part
    extra: dict[str, float] = field(default_factory=dict)


def number(text: str) -> float:
    m = _NUMBER.match(text)
    if not m:
        raise CircuitError(f"{text[:20]!r} is not a value (examples: 4.7k, 100n, 10uH, 2M)")
    x = float(m[1]) * _FACTOR.get(m[2] or "", 1.0)
    if not math.isfinite(x) or abs(x) > 1e15:
        raise CircuitError(f"{text[:20]!r} is too large")
    return x


def _node(text: str) -> str:
    if text.lower() in GROUND:
        return "0"
    if not _NODE.match(text):
        raise CircuitError(f"{text[:20]!r} is not a name of a node")
    return text


def parse(text: str) -> list[Part]:
    parts: list[Part] = []
    for line in re.split(r"[\n;]", text):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if len(line) > 200 or len(parts) >= MOST:
            raise CircuitError(f"at most {MOST} parts with 200 characters each")
        parts.append(_part(line.split()))
    if not parts:
        raise CircuitError("the circuit has no parts: one per line, for example 'R1 in out 1k'")
    names = [p.name.lower() for p in parts]
    twice = {n for n in names if names.count(n) > 1}
    if twice:
        raise CircuitError(f"{min(twice).upper()} is there twice")
    return parts


NODES = {"R": 2, "C": 2, "L": 2, "V": 2, "I": 2, "D": 2, "Q": 3, "M": 3, "S": 2, "U": 3}
FORM = {
    "R": "R1 a b 1k [watts]", "C": "C1 a b 100n [volts] [esr=0.1]",
    "L": "L1 a b 10u [amps] [dcr=0.05]",
    "V": "V1 plus minus 12, or … sine amplitude Hz [offset], pulse low high Hz duty, "
         "step low high at",
    "I": "I1 from to 0.1", "D": "D1 anode cathode 1N4148", "Q": "Q1 collector base emitter 2N3904",
    "M": "M1 drain gate source nmos_logic", "S": "S1 a b Hz duty [ron=0.02]",
    "U": "U1 out plus minus opamp [rail=12] [gbw=1M]",
}  # fmt: skip


def _part(words: list[str]) -> Part:
    name, kind = words[0], words[0][0].upper()
    name = kind + name[1:]
    if not _NAME.match(name):
        raise CircuitError(
            f"{words[0][:20]!r}: a part begins with R, C, L, V, I, D, Q, M, S or U and a number"
        )

    def wrong(why: str) -> CircuitError:
        return CircuitError(f"{name}: {why}. Written like this: {FORM[kind]}")

    n = NODES[kind]
    plain, extra = [], {}
    for w in words[1:]:
        key, eq, x = w.partition("=")
        if eq:
            if key not in {"C": ("esr",), "L": ("dcr",), "S": ("ron",),
                           "U": ("rail", "gbw")}.get(kind, ()):  # fmt: skip
                raise wrong(f"{key[:12]!r} is not known here")
            extra[key] = number(x)
            if not 0 <= extra[key] <= 1e12:
                raise wrong(f"{key} must not be negative")
        else:
            plain.append(w)
    if len(plain) < n + 1:
        raise wrong("something is missing")
    nodes, rest = tuple(_node(w) for w in plain[:n]), plain[n:]
    if kind in "DQMU":
        model = rest[0].lower()
        if kind == "U":
            if model != "opamp" or len(rest) > 1:
                raise wrong("the only model is opamp")
            if not 1 <= extra.get("gbw", 1e6) <= 1e11 or not 0.1 <= extra.get("rail", 12.0) <= 1e3:
                raise wrong("gbw from 1 Hz to 100 GHz, rail from 0.1 to 1000 V")
            return Part(name, kind, nodes, model=model, extra=extra)
        if model not in MODELS or MODELS[model][0] != kind or len(rest) > 1:
            known = ", ".join(k for k, v in MODELS.items() if v[0] == kind)
            raise wrong(f"known models are {known}")
        return Part(name, kind, nodes, model=model)
    if kind == "S":
        if len(rest) != 2:
            raise wrong("a switch needs its rate and duty")
        hz, duty = number(rest[0]), number(rest[1])
        if not 1e-3 <= hz <= 5e6 or not 0 < duty < 1:
            raise wrong("rate from 1 mHz to 5 MHz, duty between 0 and 1")
        if extra.get("ron", 1.0) <= 0:
            raise wrong("ron must be above zero")
        return Part(name, kind, nodes, wave=(hz, duty), extra=extra)
    if kind in "VI" and rest[0].lower() in SHAPES:
        shape = rest[0].lower()
        given = [number(w) for w in rest[1:]]
        need = {"sine": (2, 3), "pulse": (4, 4), "step": (3, 3)}[shape]
        if not need[0] <= len(given) <= need[1]:
            raise wrong(f"{shape} needs {need[0]} numbers")
        if shape == "sine" and not 1e-3 <= given[1] <= 1e9:
            raise wrong("the frequency must lie between 1 mHz and 1 GHz")
        if shape == "pulse" and (not 1e-3 <= given[2] <= 1e8 or not 0 < given[3] < 1):
            raise wrong("frequency from 1 mHz to 100 MHz, duty between 0 and 1")
        if shape == "step" and given[2] < 0:
            raise wrong("the step must not lie before the start")
        return Part(name, kind, nodes, wave=(shape, *given))
    if len(rest) > (1 if kind in "VI" else 2):
        raise wrong("too many words")
    value = number(rest[0])
    if kind in "RCL" and value <= 0:
        raise wrong("the value must be above zero")
    limit = number(rest[1]) if len(rest) > 1 else None
    if limit is not None and limit <= 0:
        raise wrong("the limit must be above zero")
    return Part(name, kind, nodes, value=value, limit=limit, extra=extra)


# ---- rules before anything is calculated


def rules(parts: list[Part]) -> list[dict[str, Any]]:
    """Electrical rule check: each finding with a remedy; ``stops`` when nothing can be solved."""
    out: list[dict[str, Any]] = []

    def say(rule: str, where: str, text: str, stops: bool = False) -> None:
        out.append({"rule": rule, "where": where, "text": text, "stops": stops})

    count: dict[str, list[str]] = {}
    for p in parts:
        for n in p.nodes:
            count.setdefault(n, []).append(p.name)
        if len(set(p.nodes)) == 1 or (p.kind in "RCLVIDS" and p.nodes[0] == p.nodes[1]):
            say("shorted", p.name, f"both ends of {p.name} are at {p.nodes[0]}: connect one "
                "elsewhere", p.kind in "VL")  # fmt: skip
    if "0" not in count:
        say("no_ground", "0", "no node is ground: name one node 0", True)
        return out
    if not any(p.kind in "VI" for p in parts):
        say("no_source", "-", "nothing feeds the circuit: add a source, for example V1 in 0 5")
    for n, who in count.items():
        if len(who) == 1 and n != "0":
            say("open_end", n, f"node {n} touches only {who[0]}: connect it or leave it out")
    # a path for direct current from every node to ground
    links = {"R": [(0, 1)], "L": [(0, 1)], "V": [(0, 1)], "D": [(0, 1)], "S": [(0, 1)],
             "Q": [(0, 1), (1, 2)], "M": [(0, 2)]}  # fmt: skip
    group = _groups(
        list(count),
        [(p.nodes[a], p.nodes[b]) for p in parts for a, b in links.get(p.kind, [])]
        + [(p.nodes[0], "0") for p in parts if p.kind == "U"],
    )
    for n in count:
        if group[n] != group["0"]:
            say("floating", n, f"node {n} has no path for direct current to ground: add a large "
                "resistor, for example 1M, from it to 0", True)  # fmt: skip
    # sources (and coils, for direct current) in a ring
    for kinds, rule, text in (
        ("V", "source_loop", "voltage sources in a ring: put a resistor in series"),
        ("VL", "coil_loop", "a coil lies straight across a source: give it its resistance (dcr=)"),
    ):
        seen: list[tuple[str, str]] = []
        for p in parts:
            if p.kind not in kinds or (p.kind == "L" and p.extra.get("dcr", 0) > 0):
                continue
            g = _groups(list(count), seen)
            if g[p.nodes[0]] == g[p.nodes[1]]:
                if rule == "source_loop" or not any(x["rule"] == "source_loop" for x in out):
                    say(rule, p.name, f"{p.name}: {text}", True)
                break
            seen.append((p.nodes[0], p.nodes[1]))
    return out


def _groups(nodes: list[str], pairs: list[tuple[str, str]]) -> dict[str, str]:
    up = {n: n for n in nodes}

    def top(n: str) -> str:
        while up[n] != n:
            n = up[n]
        return n

    for a, b in pairs:
        up.setdefault(a, a)
        up.setdefault(b, b)
        up[top(a)] = top(b)
    return {n: top(n) for n in up}


# ---- the deck


@dataclass(frozen=True)
class Run:
    """What to calculate: direct current, a course in time or a range of frequencies."""

    kind: str
    end_s: float = 0.0
    step_s: float = 0.0
    low_hz: float = 0.0
    high_hz: float = 0.0
    fine: bool = False
    points: int = 0  # frequency: so many even steps instead of an even number per decade
    care: int = 0  # 1, 2: easier settings when ngspice finds no way on


def _wave(p: Part, scale: float = 1.0) -> str:
    if not p.wave:
        return f"DC {p.value:.12g}"
    shape, *x = p.wave
    if shape == "sine":
        offset = x[2] if len(x) > 2 else 0.0
        return f"DC {offset:.12g} SIN({offset:.12g} {x[0]:.12g} {x[1]:.12g})"
    if shape == "step":
        edge = max(1e-12, 1e-6 * scale)
        start = f"{x[2]:.12g} {x[0]:.12g} " if x[2] > 0 else ""
        end = f"{x[2] + edge:.12g} {x[1]:.12g}"
        return f"DC {x[0]:.12g} PWL(0 {x[0]:.12g} {start}{end})"
    low, high, hz, duty = x
    edge = 1e-3 / hz
    return (f"DC {low:.12g} PULSE({low:.12g} {high:.12g} 0 {edge:.12g} {edge:.12g} "
            f"{duty / hz - edge:.12g} {1 / hz:.12g})")  # fmt: skip


def edge_of(hz: float) -> float:
    return 1e-3 / hz


def deck(parts: list[Part], run: Run) -> tuple[str, dict[str, str], dict[str, str]]:
    """Text for ngspice; the number of every node; the name of the current through every part
    (into its first pin)."""
    node: dict[str, str] = {"0": "0"}
    for p in parts:
        for n in p.nodes:
            node.setdefault(n, f"n{len(node)}")
    lines, through = ["circuit made by VECTOR"], {}
    used: set[str] = set()
    excited = False
    for i, p in enumerate(parts, 1):
        a = [node[n] for n in p.nodes]
        tag, s = f"p{i}", f"s{i}"
        # a source of 0 V in the first lead measures the current into the part
        if p.kind not in "VI":
            lines.append(f"v{tag} {a[0]} {s} 0")
            through[p.name] = f"v{tag}#branch"
        if p.kind == "R":
            lines.append(f"r{tag} {s} {a[1]} {p.value:.12g}")
        elif p.kind == "C":
            esr = p.extra.get("esr", 0.0)
            if esr:
                lines.append(f"r{tag} {s} m{i} {esr:.12g}")
            lines.append(f"c{tag} {f'm{i}' if esr else s} {a[1]} {p.value:.12g}")
        elif p.kind == "L":
            dcr = p.extra.get("dcr", 0.0)
            if dcr:
                lines.append(f"r{tag} {s} m{i} {dcr:.12g}")
            lines.append(f"l{tag} {f'm{i}' if dcr else s} {a[1]} {p.value:.12g}")
        elif p.kind in "VI":
            ac = ""
            if run.kind == "frequency" and not excited:
                ac, excited = " AC 1", True
            lines.append(f"{p.kind.lower()}{tag} {a[0]} {a[1]} {_wave(p, run.end_s)}{ac}")
            if p.kind == "V":
                through[p.name] = f"v{tag}#branch"
        elif p.kind == "D":
            lines.append(f"d{tag} {s} {a[1]} {_model(p, used)}")
        elif p.kind == "Q":
            lines.append(f"vb{tag} {a[1]} b{i} 0")
            lines.append(f"q{tag} {s} b{i} {a[2]} {_model(p, used)}")
        elif p.kind == "M":
            lines.append(f"m{tag} {s} {a[1]} {a[2]} {a[2]} {_model(p, used)} W=1u L=1u")
        elif p.kind == "S":
            hz, duty = p.wave
            edge = edge_of(hz)
            lines.append(f"vc{tag} c{i} 0 DC 1 PULSE(0 1 0 {edge:.12g} {edge:.12g} "
                         f"{duty / hz - edge:.12g} {1 / hz:.12g})")  # fmt: skip
            ron = p.extra.get("ron", 0.02)
            lines.append(f"s{tag} {s} {a[1]} c{i} 0 sw{i}")
            lines.append(f".model sw{i} SW(VT=0.5 VH=0 RON={ron:.12g} ROFF=1e7)")
        else:
            rail, gbw = p.extra.get("rail", 12.0), p.extra.get("gbw", 1e6)
            # 100 dB, one pole, slope limited, output held at the rails, 50 ohm
            cap = 1 / (2 * math.pi * gbw)
            most = SLOPE * cap * gbw
            lines += [
                f"b{tag}g 0 x{i} I={most:.12g}*tanh(v({a[1]},{a[2]})/{most:.12g})",
                f"b{tag}h x{i} 0 I={20 * most:.12g}*(max(v(x{i})-{rail:.12g},0)"
                f"+min(v(x{i})+{rail:.12g},0))",
                f"r{tag}a x{i} 0 1e5", f"c{tag} x{i} 0 {cap:.12g}",
                f"rin{tag} {a[1]} {a[2]} 1e9", f"e{tag} y{i} 0 x{i} 0 1", f"r{tag}b {s} y{i} 50",
            ]  # fmt: skip
    lines += [f".model md_{k} {MODELS[k][1]}" for k in sorted(used)]
    tol = ("1e-6", "1e-5", "1e-4")[run.care] if run.fine else ("1e-4", "3e-4", "1e-3")[run.care]
    small = ("abstol=1e-11 vntol=1e-7", "abstol=1e-9 vntol=1e-6", "abstol=1e-8 vntol=1e-5")[
        run.care
    ]
    way = "method=trap" if run.care == 1 else "method=gear maxord=2"
    lines.append(f".options reltol={tol} {small} gmin=1e-12 itl4=100 {way}")
    if run.kind == "time":
        step = run.step_s / (4 if run.fine else 1)
        lines.append(f".tran {step:.12g} {run.end_s:.12g} 0 {step:.12g}")
    elif run.kind == "frequency":
        how = f"lin {run.points}" if run.points else f"dec {80 if run.fine else 40}"
        lines.append(f".ac {how} {run.low_hz:.12g} {run.high_hz:.12g}")
    else:
        lines.append(".op")
    return "\n".join([*lines, ".end", ""]), node, through


def _model(p: Part, used: set[str]) -> str:
    used.add(p.model)
    return f"md_{p.model}"


def rates(parts: list[Part]) -> list[float]:
    """Every rate that something in the circuit repeats with."""
    out = []
    for p in parts:
        if p.kind == "S":
            out.append(float(p.wave[0]))
        elif p.wave:
            if p.wave[0] == "sine":
                out.append(float(p.wave[2]))
            elif p.wave[0] == "pulse":
                out.append(float(p.wave[3]))
    return out
