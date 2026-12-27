"""Circuit simulation with ngspice, checked by a second, finer run, the balance of energy and, for
circuits of resistors, coils, capacitors, sources and switches, by an own solver."""

from __future__ import annotations

import itertools
import math
import re
from dataclasses import replace
from fractions import Fraction
from typing import Any

from vector.electronics import circuit as C
from vector.electronics.spec import CircuitSpec
from vector.forge.catalog import JobContext, Operation, OperationError

POINTS = 400_000


def _raw(path: str) -> dict[str, Any]:
    """The binary table of ngspice: name to values."""
    import numpy as np

    with open(path, "rb") as fh:
        head, _, body = fh.read().partition(b"Binary:\n")
    text = head.decode("latin-1").split("\n")
    get = {k: v.strip() for k, _, v in (ln.partition(":") for ln in text) if v}
    nv, np_ = int(get["No. Variables"]), int(get["No. Points"])
    names = [ln.split()[1] for ln in text if ln.startswith("\t")][:nv]
    kind = np.complex128 if "complex" in get["Flags"] else np.float64
    x = np.frombuffer(body, kind, nv * np_).reshape(np_, nv)
    return {n.lower(): x[:, i] for i, n in enumerate(names)}


def _solve(parts: list[C.Part], run: C.Run, ctx: JobContext) -> tuple[Any, dict[str, Any], Any]:
    """Axis, voltage of every node, current through every part (into its first pin). Where ngspice
    finds no way on, it is asked twice more with easier settings; the comparison with a finer run
    then says what that did to the numbers."""
    for care in (0, 1, 2):
        try:
            return _once(parts, replace(run, care=care), ctx)
        except Exception as exc:
            if getattr(exc, "code", "") != "solver_failed":
                raise
            last = str(exc)
    raise OperationError("solver_failed", f"ngspice found no solution: {last}"[:400])


def _once(parts: list[C.Part], run: C.Run, ctx: JobContext) -> tuple[Any, dict[str, Any], Any]:
    import numpy as np

    text, node, through = C.deck(parts, run)
    name = "fine.cir" if run.fine else "circuit.cir"
    with open(name, "w", encoding="ascii") as fh:
        fh.write(text)
    log = ctx.run_solver("ngspice", ["-n", "-b", "-r", "out.raw", name], ctx.solver_timeout_s)
    try:
        got = _raw("out.raw")
    except (OSError, KeyError, ValueError) as exc:
        why = [ln for ln in log.splitlines() if "rror" in ln or "singular" in ln][-2:]
        said = " | ".join(why) or "it does not converge"
        raise OperationError("solver_failed", said) from exc
    first = next(iter(got.values()))
    axis = np.real(got.get("time", got.get("frequency", np.arange(len(first)))))
    volts = {n: got.get(f"v({k})", got.get(k)) if k != "0" else np.zeros(len(first), first.dtype)
             for n, k in node.items()}  # fmt: skip
    amps = {}
    for p in parts:
        if p.name in through:
            key = through[p.name]
            amps[p.name] = got.get(key, got.get(f"i({key.split('#')[0]})"))
    if not len(axis):
        raise OperationError("solver_failed", "it stopped at the start")
    if run.kind == "time" and axis[-1] < run.end_s * (1 - 1e-6):
        raise OperationError("solver_failed", f"ngspice stopped at t = {axis[-1]:.4g} s")
    return axis, volts, amps


def _sweep(parts: list[C.Part], run: C.Run, show: str, ctx: JobContext) -> Any:
    """A frequency response with more points where the output peaks and where it has fallen by
    3 dB: a sharp resonance lies between the points of an even sweep."""
    import numpy as np

    axis, volts, amps = _solve(parts, run, ctx)
    amps = {k: v for k, v in amps.items() if v is not None}
    for _ in range(12):
        db = 20 * np.log10(np.maximum(np.abs(volts[show]), 1e-15))
        top, spots = int(np.argmax(db)), []
        if 0 < top < len(db) - 1 and db[top] - min(db[top - 1], db[top + 1]) > 0.02:
            spots.append((top - 1, top + 1))
        else:
            under = db < db[top] - 20 * math.log10(math.sqrt(2))
            for i in np.flatnonzero(under[1:] != under[:-1]):
                if abs(db[i + 1] - db[i]) > 0.05:
                    spots.append((int(i), int(i) + 1))
        spots = [s for s in spots if axis[s[1]] / axis[s[0]] > 1 + 1e-7]
        if not spots:
            break
        for a, b in sorted(spots, reverse=True)[:4]:  # from above, so that places stay
            near = replace(run, low_hz=float(axis[a]), high_hz=float(axis[b]),
                           points=36 if run.fine else 24)  # fmt: skip
            f, v, i = _solve(parts, near, ctx)
            new = ~np.isin(f, axis) & (np.min(np.abs(np.subtract.outer(f, axis)), axis=1)
                                       > 1e-9 * f)  # fmt: skip
            order = np.argsort(np.r_[axis, f[new]])
            volts = {n: np.r_[x, v[n][new]][order] for n, x in volts.items()}
            amps = {n: np.r_[x, i[n][new]][order] for n, x in amps.items()}
            axis = np.r_[axis, f[new]][order]
    return axis, volts, amps


def _source(p: C.Part, t: Any) -> Any:
    """What a source gives at these times, without its short edges."""
    import numpy as np

    if not p.wave:
        return np.full(len(t), p.value)
    shape, *x = p.wave
    if shape == "sine":
        return (x[2] if len(x) > 2 else 0.0) + x[0] * np.sin(2 * math.pi * x[1] * t)
    if shape == "step":
        return np.where(t > x[2], x[1], x[0])
    return np.where((t >= 0) & ((t * x[2]) % 1.0 < x[3]), x[1], x[0])


LINEAR = set("RCLVIS")


def own(
    parts: list[C.Part], run: C.Run, hz: Any = None, part: int = 1
) -> tuple[Any, dict[str, Any]] | None:
    """The same linear circuit without ngspice: nodal equations with currents of sources and
    coils, solved directly (frequency, direct current) or in equal small steps (time)."""
    import numpy as np

    if any(p.kind not in LINEAR for p in parts):
        return None
    names = [n for n in dict.fromkeys(x for p in parts for x in p.nodes) if n != "0"]
    at = {n: i for i, n in enumerate(names)}
    extra = [p for p in parts if p.kind in "VL"]
    esr = [p for p in parts if p.kind == "C" and p.extra.get("esr")]
    size = len(names) + len(extra) + len(esr)
    row = {p.name: len(names) + i for i, p in enumerate([*extra, *esr])}

    def matrices(on: dict[str, bool]) -> tuple[Any, Any]:
        g, c = np.zeros((size, size)), np.zeros((size, size))

        def two(m: Any, p: C.Part, x: float) -> None:
            a, b = (at.get(n, -1) for n in p.nodes)
            for i, j, s in ((a, a, x), (b, b, x), (a, b, -x), (b, a, -x)):
                if i >= 0 and j >= 0:
                    m[i, j] += s

        for p in parts:
            if p.kind == "R":
                two(g, p, 1 / p.value)
            elif p.kind == "S":
                two(g, p, 1 / p.extra.get("ron", 0.02) if on[p.name] else 1e-7)
            elif p.name in row:
                k = row[p.name]
                for n, s in zip(p.nodes, (1.0, -1.0), strict=True):
                    if n != "0":
                        g[at[n], k] += s
                        g[k, at[n]] += s
                if p.kind == "L":
                    c[k, k] = -p.value
                    g[k, k] = -p.extra.get("dcr", 0.0)
                elif p.kind == "C":  # u = esr·i + q/C, differentiated: i = C·(du/dt - esr·di/dt)
                    g[k] = 0.0
                    g[k, k] = 1.0
                    for n, s in zip(p.nodes, (1.0, -1.0), strict=True):
                        if n != "0":
                            c[k, at[n]] = -s * p.value
                    c[k, k] = p.value * p.extra["esr"]
            elif p.kind == "C":
                two(c, p, p.value)
        return g, c

    def push(t: Any, ac: bool = False) -> Any:
        b = np.zeros((size, len(t)))
        excited = False
        for p in parts:
            if p.kind not in "VI":
                continue
            u = _source(p, t) if not ac else np.full(len(t), 0.0 if excited else 1.0)
            excited = True
            if p.kind == "V":
                b[row[p.name]] = u
            else:
                for n, s in zip(p.nodes, (-1.0, 1.0), strict=True):
                    if n != "0":
                        b[at[n]] += s * u
        return b

    if run.kind == "frequency":
        g, c = matrices({p.name: True for p in parts if p.kind == "S"})
        b = push(np.zeros(1), ac=True)[:, 0]
        x = np.array([np.linalg.solve(g + 2j * math.pi * f * c, b) for f in hz])
        return hz, {n: x[:, i] for n, i in at.items()}
    # as ngspice: before the start switches are open and pulses low
    on0 = {p.name: run.kind == "dc" for p in parts if p.kind == "S"}
    g, c = matrices(on0)
    x0 = np.linalg.solve(g, push(np.full(1, -1e-30))[:, 0])
    if run.kind == "dc":
        return np.zeros(1), {n: x0[i : i + 1] for n, i in at.items()}
    n = int(min(200_000, max(20_000, 200 * run.end_s * max([0.0, *C.rates(parts)])))) // part
    h = run.end_s / n
    t = np.arange(n + 1) * h
    half, last = push(t[1:] - h / 2), push(t[1:] - 1e-6 * h)
    states = {p.name: ((t[1:] - h / 2) * p.wave[0]) % 1.0 < p.wave[1]
              for p in parts if p.kind == "S"}  # fmt: skip
    code = np.zeros(n, int)
    for i, s in enumerate(states.values()):
        code |= s.astype(int) << i
    # every step once whole and once in two halves, backward; twice the second less the first is
    # of second order and forgets what a switch has made to jump
    step: dict[int, Any] = {}
    for k in np.unique(code):
        g, c = matrices({name: bool(k >> i & 1) for i, name in enumerate(states)})
        one, two = np.linalg.inv(c / h + g), np.linalg.inv(2 * c / h + g)
        ahead = two @ (2 * c / h)
        step[int(k)] = 2 * ahead @ ahead - one @ (c / h), 2 * ahead @ two, 2 * two - one
    x = np.zeros((n + 1, size))
    x[0] = x0
    for i in range(n):
        keep, first, second = step[int(code[i])]
        x[i + 1] = keep @ x[i] + first @ half[:, i] + second @ last[:, i]
    return t, {name: x[:, i] for name, i in at.items()}


def _check(name: str, ok: bool, detail: str) -> dict[str, str]:
    return {"name": name, "status": "passed" if ok else "failed", "detail": detail}


def _length(parts: list[C.Part]) -> float:
    """A course long enough to settle, guessed from the parts."""
    r = [p.value for p in parts if p.kind == "R"] or [1.0]
    caps = [p.value for p in parts if p.kind == "C"]
    coils = [p.value for p in parts if p.kind == "L"]
    slow = (
        [min(r) * max(caps) if coils and caps else sorted(r)[len(r) // 2] * max(caps)]
        if caps
        else []
    )
    slow += [2 * math.pi * math.sqrt(max(caps) * max(coils))] if caps and coils else []
    slow += [max(coils) / min(r)] if coils else []
    rate = C.rates(parts)
    jumps = [2 * p.wave[3] for p in parts if p.kind in "VI" and p.wave and p.wave[0] == "step"]
    return float(
        max(
            [10 / f for f in rate]
            + [10 * x for x in slow]
            + jumps
            + [1e-6 if slow or rate else 1e-3]
        )
    )


def _limits(
    p: C.Part, u: Any, i: Any, rms: float, watts: float
) -> list[tuple[str, float, float, str]]:
    """What a part bears: quantity, value, limit, unit."""
    import numpy as np

    v, a = float(np.abs(u).max()), float(np.abs(i).max())
    if p.kind == "R":
        return [("power", watts, p.limit or 0.25, "W")]
    if p.kind == "C" and p.limit:
        return [("voltage", v, p.limit, "V")]
    if p.kind == "L" and p.limit:
        return [("current", a, p.limit, "A")]
    if p.model in C.MODELS:
        top = C.MODELS[p.model][2]
        back = float(max(0.0, -u.min())) if p.kind == "D" and p.model != "zener5v1" else v
        out = [("current", rms, top["a"], "A"), ("power", watts, top["w"], "W")]
        return out if p.model == "zener5v1" else [("voltage", back, top["v"], "V"), *out]
    return []


def op_circuit(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    import numpy as np

    spec = CircuitSpec.model_validate(args.get("circuit") or {})
    try:
        parts = C.parse(spec.circuit)
    except C.CircuitError as exc:
        raise OperationError("invalid_spec", str(exc)) from exc
    found = C.rules(parts)
    stops = [f["text"] for f in found if f["stops"]]
    if stops:
        raise OperationError("invalid_spec", "; ".join(stops))
    nodes = [n for n in dict.fromkeys(x for p in parts for x in p.nodes) if n != "0"]
    show = spec.output if spec.output in nodes else ""
    if spec.output and not show:
        raise OperationError("invalid_spec", f"there is no node {spec.output!r}")
    if not show:
        named = [n for n in nodes if n.lower() in ("out", "vout", "output", "load")]
        show = named[0] if named else nodes[-1]
    data: dict[str, Any] = {
        "analysis": spec.analysis, "low_edge_hz": None, "high_edge_hz": None,
        "output": show, "nodes": nodes, "rules": found,
        "parts": [{"name": p.name, "kind": p.kind, "nodes": p.nodes, "label": label(p)}
                  for p in parts],
        "assumed": ["parts without tolerance, heat or stray capacitance; diodes and transistors "
                    "with typical values from data sheets"],
    }  # fmt: skip
    if spec.analysis == "frequency":
        if spec.high_hz <= spec.low_hz * 1.01:
            raise OperationError("invalid_spec", "high_hz must lie above low_hz")
        if not any(p.kind in "VI" for p in parts):
            raise OperationError("invalid_spec", "a frequency response needs a source")
        run = C.Run("frequency", low_hz=spec.low_hz, high_hz=spec.high_hz)
    elif spec.analysis == "dc":
        run = C.Run("dc")
    else:
        quick = [1 / f / 200 for f in C.rates(parts)]
        # guessed, but never longer than can be calculated: whether it settled is said below
        end = spec.end_s or min([_length(parts), *(0.24 * POINTS * q for q in quick)])
        step = min([end / 2000, *quick])
        if end / step > POINTS:
            raise OperationError(
                "invalid_spec", f"{end:.3g} s are too long for the fastest rate: at most "
                f"{POINTS * step:.3g} s")  # fmt: skip
        run = C.Run("time", end_s=end, step_s=step)
    if run.kind == "frequency":
        axis, volts, amps = _sweep(parts, run, show, ctx)
    else:
        axis, volts, amps = _solve(parts, run, ctx)
    if run.kind == "time" and not spec.end_s and not _steady(axis, volts[show], parts)[0]:
        # the guess was too short: once more, as long as can be calculated in a reasonable time
        longer = min(5 * end, *(POINTS * q for q in quick)) if quick else 5 * end
        if longer > 1.5 * end:
            end = longer
            run = C.Run("time", end_s=end, step_s=step if quick else end / 2000)
            step = run.step_s
            axis, volts, amps = _solve(parts, run, ctx)
    ctx.keep("circuit.cir")
    about = re.search(r"ngspice-([\w.]+)", ctx.run_solver("ngspice", ["-v"], 20))
    ctx.engines["ngspice"] = about[1] if about else "version not said"
    checks: list[dict[str, str]] = []
    out = volts[show]

    # a second run, finer: do the numbers stand?
    if run.kind == "time":
        few = end / step <= POINTS / 4
        fine = C.Run("time", end_s=end, step_s=step, fine=True) if few else C.Run(
            "time", end_s=end, step_s=step / 1.5)  # fmt: skip
        a2, v2, _ = _solve(parts, fine, ctx)
        worst = max(_apart(axis, volts[n], a2, v2[n], edges=n == show) for n in nodes)
        checks.append(_check("fine_enough", worst < 0.01,
                             f"{show} differs by {worst:.2%} of its range in a finer run "
                             "(other nodes: mean values)"))  # fmt: skip
    else:
        again = replace(run, fine=True)
        a2, v2, _ = (_sweep(parts, again, show, ctx) if run.kind == "frequency"
                     else _solve(parts, again, ctx))  # fmt: skip
        worst = max(_beside(axis, volts[n], a2, v2[n]) for n in nodes)
        said = f"a run with tighter limits differs by {worst:.2%}"
        ok = worst < 0.01
        if run.kind == "frequency":  # what is reported must not depend on where the points lie
            one, two = (_response(f, x, parts[0]) for f, x in ((axis, out), (a2, v2[show])))
            peak = abs(one["gain_most_db"] - two["gain_most_db"])
            edge = max((abs(one[k] / two[k] - 1) if one[k] and two[k] else float(one[k] != two[k])
                        for k in ("low_edge_hz", "high_edge_hz")), default=0.0)  # fmt: skip
            ok = ok and peak < 0.05 and edge < 0.01
            said += (f"; with its own, closer points the peak differs by {peak:.3f} dB and the "
                     f"3 dB edges by {edge:.2%}")  # fmt: skip
        checks.append(_check("fine_enough", ok, said))
    try:
        ref = own(parts, run, axis)
        if ref is not None and run.kind == "time":  # does it stand by itself?
            half = own(parts, run, axis, 2)
            if half is None or _apart(*half_of(half, show), *half_of(ref, show)) > 2e-3:
                ref = None
                data["assumed"].append("something here is too fast for VECTOR's own solver: only "
                                       "ngspice calculated this circuit")  # fmt: skip
        elif ref is None:
            data["assumed"].append("VECTOR's own solver does not know diodes, transistors and "
                                   "amplifiers: only ngspice calculated this circuit")  # fmt: skip
    except np.linalg.LinAlgError:
        ref = None
        data["assumed"].append("VECTOR's own solver found no solution: only ngspice calculated "
                               "this circuit")  # fmt: skip
    if ref is not None:
        worst = max(_apart(ref[0], ref[1][n], axis, volts[n], edges=n == show) for n in nodes)
        checks.append(_check("second_solver", worst < 0.01,
                             f"VECTOR's own nodal solver agrees within {worst:.2%}"
                             + (f" ({show}: whole course, other nodes: mean values)"
                                if run.kind == "time" else "")))  # fmt: skip
    if run.kind == "frequency":
        source = next(p for p in parts if p.kind in "VI")
        data.update(_response(axis, out, source))
    else:
        rows: list[dict[str, Any]] = []
        over: list[str] = []
        w = _window(axis, parts) if run.kind == "time" else np.ones(1, bool)
        total = given = 0.0
        for p in parts:
            a, b = volts[p.nodes[0]], volts[p.nodes[1]]
            if p.kind == "I":
                i = _source(p, axis)
            elif p.name in amps and amps[p.name] is not None:
                i = amps[p.name]
            else:
                continue
            u = a - b if p.kind not in "QM" else a - volts[p.nodes[2]]
            watts = _mean(axis, u * i, w)
            if p.kind == "U":
                watts = 0.0
            total += watts
            given += max(0.0, -watts) if p.kind in "VI" else 0.0
            rms = math.sqrt(_mean(axis, i * i, w))
            limits: list[dict[str, Any]] = []
            row = {
                "name": p.name,
                "label": label(p),
                "volts": _mean(axis, u, w),
                "amps": _mean(axis, i, w),
                "amps_rms": rms,
                "amps_most": float(np.abs(i).max()),
                "watts": watts,
                "limits": limits,
            }
            for what, x, most, unit in _limits(p, u, i[w], rms, abs(watts)):
                limits.append({"what": what, "value": x, "limit": most, "unit": unit,
                                      "ok": x <= most})  # fmt: skip
                if x > most:
                    over.append(f"{p.name}: {what} {x:.3g} {unit}, limit {most:.3g} {unit}")
            rows.append(row)
        data["stress"] = rows
        data["given_w"] = given
        checks.append(_check("within_limits", not over, "; ".join(over)[:600] or
                             "no part above its limit"))  # fmt: skip
        x = np.real(out)
        data["measured"] = {
            "mean": _mean(axis, x, w), "rms": math.sqrt(_mean(axis, x * x, w)),
            "least": float(x[w].min()), "most": float(x[w].max()),
            "ripple": _steady(axis, x, parts)[1] if run.kind == "time" else 0.0,
            "peak": float(x.max()), "end": float(x[-1]),
        }  # fmt: skip
        if run.kind == "time":
            n = np.flatnonzero(w)
            data["settled"] = _steady(axis, x, parts)[0]
            data["end_s"] = end
            data["window_s"] = [float(axis[n[0]]), float(axis[-1])]
        else:
            data["settled"] = True
        # before it has settled, energy still goes into the stores
        if given > 0 and data["settled"] and not any(p.kind in "UQ" for p in parts):
            said = f"power given and taken differ by {abs(total) / given:.1%}"
            said += " in the last part" if run.kind == "time" else ""
            checks.append(_check("balance", abs(total) <= 0.03 * given, said))
    data["course"] = _course(axis, volts, amps, nodes, parts)
    data["checks"] = checks
    # the limits of the parts say nothing about the solution itself
    solved = [c for c in checks if c["name"] != "within_limits"]
    data["verified"] = bool(solved) and all(c["status"] == "passed" for c in checks)
    return data


def _beside(ta: Any, a: Any, tb: Any, b: Any) -> float:
    """Greatest distance of two frequency responses (or of two steady states), at the points both
    have: beside a sharp peak a value read between two points says nothing."""
    import numpy as np

    if len(ta) > 1:
        at = np.clip(np.searchsorted(tb, ta * (1 - 1e-6)), 0, len(tb) - 1)
        both = np.abs(tb[at] / ta - 1) < 1e-6
        if both.sum() > 10:
            return float(np.abs(a[both] - b[at[both]]).max() / max(np.abs(b).max(), 1e-6))
        x = np.log(tb)
        b = np.interp(np.log(ta), x, b.real) + 1j * np.interp(np.log(ta), x, b.imag)
    return float(np.abs(a - b).max() / max(np.abs(b).max(), 1e-6))


def half_of(x: tuple[Any, dict[str, Any]], node: str) -> tuple[Any, Any]:
    return x[0], x[1][node]


def label(p: C.Part) -> str:
    if p.model:
        return p.model.upper() if p.model != "opamp" else "op amp"
    if p.kind == "S":
        return f"{_si(p.wave[0])}Hz {p.wave[1]:.0%}"
    if p.wave:
        shape, *x = p.wave
        if shape == "sine":
            return f"{x[0]:g} V {_si(x[1])}Hz".replace("V", "A" if p.kind == "I" else "V")
        return f"{x[0]:g} → {x[1]:g} {'A' if p.kind == 'I' else 'V'}"
    return _si(p.value) + {"R": "Ω", "C": "F", "L": "H", "V": "V", "I": "A"}[p.kind]


def _si(x: float) -> str:
    for s, k in (("G", 1e9), ("M", 1e6), ("k", 1e3), ("", 1.0), ("m", 1e-3), ("µ", 1e-6),
                 ("n", 1e-9), ("p", 1e-12)):  # fmt: skip
        if abs(x) >= k * 0.99999:
            return f"{x / k:.4g} {s}"
    return f"{x:.3g} "


def _mean(t: Any, x: Any, w: Any) -> float:
    import numpy as np

    a, b = t[w], np.real(x[w])
    return float(np.trapezoid(b, a) / (a[-1] - a[0])) if len(a) > 1 else float(b[-1])


def _steady(t: Any, out: Any, parts: list[C.Part]) -> tuple[bool, float]:
    """Whether the course has settled, and its ripple. With something that repeats: the swing
    within the last period, without the slow drift across it, and settled when the mean of one
    period hardly changes any more over the last quarter. Else the last quarter as a whole."""
    import numpy as np

    x = np.real(out)
    end = float(t[-1])
    rate = C.rates(parts)
    if not rate:
        w = _window(t, parts)
        n = np.flatnonzero(w)
        before = max(0, n[0] - len(n))
        old = _mean(t, x, slice(before, n[0] + 1)) if n[0] > 1 else math.nan
        span = float(np.ptp(x)) or 1.0
        return bool(abs(old - _mean(t, x, w)) < 0.01 * span), float(np.ptp(x[w]))
    period = _common(rate)
    if period is None or end < 2 * period:
        return False, float(np.ptp(x[_window(t, parts)]))
    count = max(2, math.floor(end / 4 / period))
    marks = end - period * np.arange(count, -1, -1)
    area = np.r_[0.0, np.cumsum(np.diff(t) * (x[1:] + x[:-1]) / 2)]
    means = np.diff(np.interp(marks, t, area)) / period
    last = t >= marks[-2]
    a, b = np.interp(marks[-2:], t, x)
    ripple = float(np.ptp(x[last] - a - (b - a) * (t[last] - marks[-2]) / period))
    level = max(abs(float(means[-1])), 1e-9)
    drift = float(np.ptp(means))
    return bool(drift <= max(0.1 * ripple, 1e-3 * level)), ripple


def _common(rate: list[float]) -> float | None:
    """The time after which everything repeats together, or None when nothing short enough does."""
    low = min(rate)
    parts = [Fraction(r / low).limit_denominator(60) for r in rate]
    if any(abs(float(p) - r / low) > 1e-6 * r / low for p, r in zip(parts, rate, strict=True)):
        return None
    return math.lcm(*(p.denominator for p in parts)) / low


def _window(t: Any, parts: list[C.Part]) -> Any:
    """The last quarter, cut to whole common periods."""
    end = t[-1]
    long = end / 4
    rate = C.rates(parts)
    if rate:
        period = _common(rate) or 1 / min(rate)
        if period <= end:
            long = max(1, math.floor(long / period)) * period
    return t >= max(0.0, end - long * (1 + 1e-9))


def _apart(ta: Any, a: Any, tb: Any, b: Any, edges: bool = True) -> float:
    """Usual distance of two courses, as a share of their range; without ``edges`` only of their
    mean values (a node that jumps differs at every edge by the time of one step)."""
    import numpy as np

    if len(ta) == 1:
        return float(abs(a[-1] - b[-1]) / max(abs(a[-1]), abs(b[-1]), 1e-9))
    if np.iscomplexobj(a) or np.iscomplexobj(b):
        return float(np.abs(a - b).max() / max(np.abs(b).max(), 1e-12)) if len(a) == len(b) else (
            _apart(ta, np.abs(a), tb, np.abs(b)))  # fmt: skip
    t = np.linspace(0, min(ta[-1], tb[-1]), 20_001)
    x, y = np.interp(t, ta, a), np.interp(t, tb, b)
    span = max(np.ptp(y), 1e-3 * np.abs(y).max(), 1e-9)
    off = np.sqrt(np.mean((x - y) ** 2)) if edges else abs(np.mean(x - y))
    return float(off / span)


def _response(f: Any, out: Any, source: C.Part) -> dict[str, Any]:
    """Gain and phase of the output for 1 V (or 1 A) at the first source."""
    import numpy as np

    size = np.maximum(np.abs(out), 1e-15)
    db = 20 * np.log10(size)
    top = int(np.argmax(db))
    level = db[top] - 20 * math.log10(math.sqrt(2))

    def edge(order: Any) -> float | None:
        for a, b in itertools.pairwise(order):
            if db[b] < level <= db[a]:
                k = (db[a] - level) / (db[a] - db[b])
                return float(f[a] * (f[b] / f[a]) ** k)
        return None

    return {
        "from": source.name, "gain_low_db": float(db[0]), "gain_most_db": float(db[top]),
        "peak_hz": float(f[top]),
        "low_edge_hz": edge(list(range(top, -1, -1))),
        "high_edge_hz": edge(list(range(top, len(f)))),
    }  # fmt: skip


def _course(axis: Any, volts: Any, amps: Any, nodes: list[str], parts: list[C.Part]) -> Any:
    import numpy as np

    if len(axis) == 1:
        return {"dc": {n: float(volts[n][-1]) for n in nodes}}
    if np.iscomplexobj(volts[nodes[0]]):
        return {"hz": axis.tolist(),
                "db": {n: (20 * np.log10(np.maximum(np.abs(volts[n]), 1e-15))).tolist()
                       for n in nodes},
                "phase": {n: np.degrees(np.unwrap(np.angle(volts[n]))).tolist()
                          for n in nodes}}  # fmt: skip
    # least and most of every stretch, so that no peak is lost in the picture
    n = 400
    cut = np.unique(np.searchsorted(axis, np.linspace(0, axis[-1], n + 1)))
    cut = cut[cut < len(axis)]

    def thin(x: Any) -> list[float]:
        both = np.c_[np.minimum.reduceat(x, cut), np.maximum.reduceat(x, cut)]
        return [float(v) for v in both.ravel()]

    # the last stretch closely
    w = np.flatnonzero(_window(axis, parts))
    rate = C.rates(parts)
    a = max(w[0], int(np.searchsorted(axis, axis[-1] - 4 / max(rate)))) if rate else w[0]
    near = np.linspace(axis[a], axis[-1], 500)
    coils = {p.name: amps[p.name] for p in parts if p.kind == "L"}
    every = [(k, volts[k]) for k in nodes] + [(f"i({k})", x) for k, x in coils.items()]
    return {"t": np.repeat(axis[cut], 2).tolist(), "v": {k: thin(x) for k, x in every},
            "near_t": near.tolist(),
            "near": {k: np.interp(near, axis, x).tolist() for k, x in every}}  # fmt: skip


OPS = [
    Operation("circuit.run", op_circuit, ("numpy",), "simulate a circuit with ngspice"),
]
