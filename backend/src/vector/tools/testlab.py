"""Materials test lab (``vector.testlab``; Directive #6 M7): tensile, peel, viscosity, ageing and
relaxation data from CSV text, theory of moulding and fibre spinning, lap joints, experiment plans
and statistics. Pure computation (R0, ``testlab.model``). Methods and limits: docs/testlab.md."""

from __future__ import annotations

import math
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, Field, StringConstraints, model_validator

from vector.tools.base import Args, Tool, ToolContext, define
from vector.tools.models import Limits
from vector.tools.protection import _list, _of, _say
from vector.tools.sensing import Key, Model, Num, SensorOut, _f, _health, _sources, handler

CAP = "testlab.model"
NOTE = "Calculated by VECTOR; it measured nothing itself."
SHOWN = "Example with calculated values, not measured. "
TYPICAL = "Material values are typical ones from memory: check the data sheets."
Csv = Annotated[str, Field(max_length=200_000, description="measured table as CSV text with one "
                           "row of headings and units; empty: a calculated example")]  # fmt: skip


def _plain(s: str) -> str:
    return "".join(c for c in s if c.isprintable() and c not in "<>[]`|")


def _name(s: str) -> str:
    s = _plain(s).strip()
    if not s:
        raise ValueError("a name needs letters or digits")
    return s


Label = Annotated[str, StringConstraints(min_length=1, max_length=24), AfterValidator(_name)]


def _sheet(rows: list[list[str]]) -> str:
    """CSV text; a heading that a spreadsheet would take for a formula gets an apostrophe."""
    import csv
    import io

    out = io.StringIO()
    head = [f"'{h}" if h.lstrip()[:1] in ("=", "+", "-", "@") else h for h in rows[0]]
    csv.writer(out, lineterminator="\n").writerows([head, *rows[1:]])
    return out.getvalue().rstrip("\n")


def _thin(n: int, most: int = 400) -> Any:
    import numpy as np

    return np.unique(np.linspace(0, n - 1, min(n, most)).astype(int))


def _notes(notes: list[str]) -> str:
    return "".join(f"Table: {n}. " for n in notes)


def _p(p: float) -> str:
    return "p below 0.001" if p < 0.001 else f"p {p:.2g}"


# ---- tensile test


class TensileArgs(Args):
    csv: Csv = ""
    show: Literal["metal", "plastic", "rubber", "brittle"] = Field(
        "metal", description="the calculated example when csv is empty"
    )
    area_mm2: Num | None = _f(1e-4, 1e6, None, "cross-section, when the table holds forces")
    length_mm: Num | None = _f(0.1, 1e5, None, "gauge length, when the table holds travel")
    method: Literal["auto", "iso"] = Field(
        "auto", description="stiffness: steepest straight part, or 0.05 to 0.25 % after ISO 527"
    )
    offset: Num = _f(0.0001, 0.05, 0.002, "lasting strain of the proof stress")


KINDS = {
    "rubber": "it stretches like rubber",
    "brittle": "it breaks without yielding: brittle",
    "drawn": "it yields and is then drawn out: tough",
    "necked": "it yields, forms a neck and breaks: ductile",
    "ductile": "it yields and breaks near its greatest stress: ductile",
}


def _tensile(a: TensileArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.kernel import budget
    from vector.testlab import table as tb
    from vector.testlab import tensile as ts

    notes: list[str] = []
    curves: list[tuple[str, Any, Any]] = []
    if a.csv.strip():
        t = tb.read(a.csv, [tb.SPECIMEN, tb.STRAIN, tb.SIGMA, tb.LOAD, tb.TRAVEL],
                    ("strain", "stress"))  # fmt: skip
        n, notes = t.numbers, t.notes
        if "stress" in n:
            s = np.array(n["stress"])
        elif "force" in n and a.area_mm2:
            s = np.array(n["force"]) / a.area_mm2
        else:
            raise ValueError("the table needs a stress column, or a force column and area_mm2")
        if "strain" in n:
            e = np.array(n["strain"])
        elif "travel" in n and a.length_mm:
            e = np.array(n["travel"]) / a.length_mm
            notes.append("strain from the travel of the machine holds its own give: the stiffness "
                         "comes out too low")  # fmt: skip
        else:
            raise ValueError("the table needs a strain column, or a travel column and length_mm")
        named = tb.groups(t, "specimen")
        if len(named) > 30:
            raise ValueError("at most 30 specimens")
        if "strain" in t.guessed and float(np.max(e)) <= 1.5 and float(np.max(s)) > 20:
            # a stiffness of only a few times the strength: these numbers are percent
            i = named[0][1]
            try:
                soft = ts.stiffness(e[i], s[i])["e"] < 5 * float(np.max(s[i]))
            except ValueError:
                soft = False
            if soft:
                e = e / 100
                notes.remove("strain has no unit: read as a fraction")
                notes.append("strain has no unit: read as percent, a fraction gives a stiffness "
                             "too low for this strength")  # fmt: skip
        curves = [(name, e[rows], s[rows]) for name, rows in named]
    else:
        curves = [("1", *ts.example(a.show))]
    keep = ("e_mpa", "r2", "e_err", "toe", "proof_mpa", "yield_mpa", "yield_strain", "strength_mpa",
            "strength_strain", "break_mpa", "break_strain", "left_strain", "tough_mj",
            "resilience_mj", "n", "k_mpa", "kind")  # fmt: skip
    rows: list[dict[str, Any]] = []
    drawn: list[dict[str, Any]] = []
    last: dict[str, Any] = {}
    for name, e, s in curves:
        budget.check()
        r = last = ts.analyse(e, s, a.method, a.offset)
        i = _thin(len(r["strain"]), 300)
        rows.append({"name": name, **{k: r[k] for k in keep}, "coarse": r["coarse"]})
        drawn.append({"name": name, "strain": _list(100 * r["strain"][i]),
                      "mpa": _list(r["stress"][i])})  # fmt: skip
    means: dict[str, Any] = {}
    spread: dict[str, Any] = {}
    for k in keep[:-1]:
        v = [float(r[k]) for r in rows if r[k] is not None]
        means[k] = float(np.mean(v)) if v else None
        spread[k] = float(np.std(v, ddof=1)) if len(v) > 1 else None
    kinds = [str(r["kind"]) for r in rows]
    kind = max(set(kinds), key=kinds.count)
    data = {
        **means, "kind": kind, "count": len(rows), "spread": spread, "specimens": rows,
        "curves": drawn, "offset": a.offset, "example": not a.csv.strip(), "notes": notes,
        "break_pct": 100 * means["break_strain"], "coarse": any(r["coarse"] for r in rows),
        "line": {"from": 100 * last["fit_from"], "to": 100 * last["fit_to"], "e": last["e_mpa"]},
    }  # fmt: skip

    def pm(k: str, unit: str, f: float = 1.0) -> str:
        sd = spread[k]
        more = f" (standard deviation {_say(sd * f)})" if sd is not None else ""
        return f"{_say(means[k] * f)} {unit}{more}"

    text = "" if a.csv.strip() else SHOWN
    if len(rows) > 1:
        text += f"{len(rows)} specimens. "
    text += (
        f"Stiffness {pm('e_mpa', 'GPa', 0.001) if means['e_mpa'] > 1000 else pm('e_mpa', 'MPa')}"
    )
    if means["yield_mpa"] is not None:
        text += f", yield {pm('yield_mpa', 'MPa')}"
    elif means["proof_mpa"] is not None and kind != "rubber":
        text += f", {100 * a.offset:g}% proof stress {pm('proof_mpa', 'MPa')}"
    text += (
        f", strength {pm('strength_mpa', 'MPa')}, strain at break {pm('break_strain', '%', 100)}, "
        f"toughness {pm('tough_mj', 'MJ/m³')}; {KINDS[kind]}. "
    )
    if data["coarse"]:
        text += (
            "Few points in the straight part: the stiffness and the proof stress are only right if "
            "it ends after the last of them; else they come out too low. "
        )
    elif means["e_err"] > 0.03:
        sure = 200 * means["e_err"]
        text += f"The points scatter: the stiffness is sure to about ±{sure:.0f}% only. "
    elif min(r["r2"] for r in rows) < 0.98:
        text += "The straight part is not very straight: check the start of the curve. "
    if len(set(kinds)) > 1:
        text += "The specimens fail in different ways: look at each one. "
    return data, text + _notes(notes)


# ---- viscosity


class RheologyArgs(Args):
    csv: Csv = ""
    law: Literal["auto", "newton", "power", "cross", "carreau", "bingham", "casson", "herschel"] = (
        "auto"
    )
    shift: Literal["arrhenius", "wlf"] = Field("arrhenius", description="law for temperature")
    rate: Num = _f(1e-6, 1e8, 100.0, "shear rate asked for, 1/s")
    temp_c: Num | None = _f(-150, 600, None, "temperature asked for")


LAW_NAMES = {
    "newton": "Newton (no thinning)", "power": "power", "cross": "Cross",
    "carreau": "Carreau", "bingham": "Bingham", "casson": "Casson",
    "herschel": "Herschel-Bulkley",
}  # fmt: skip


def _melt_example() -> str:
    import numpy as np

    from vector.testlab import flow

    rng, p = np.random.default_rng(11), flow.P_BY_KEY["pp"]
    rows = ["temperature (C),shear rate (1/s),viscosity (Pa.s)"]
    for t in (190, 210, 230):
        eta, g = p.eta(t), np.logspace(-1, 3.5, 14)
        for x, y in zip(g, eta(g), strict=True):
            rows.append(f"{t},{x:.4g},{y * (1 + rng.normal(0, 0.02)):.4g}")
    return "\n".join(rows)


def _rheology(a: RheologyArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.kernel import budget
    from vector.testlab import flow
    from vector.testlab import table as tb

    own = bool(a.csv.strip())
    t = tb.read(a.csv if own else _melt_example(), [tb.RATE, tb.VISCOSITY, tb.SHEAR, tb.TEMP],
                ("rate", "viscosity"))  # fmt: skip
    n, notes = t.numbers, t.notes
    if "rate" not in n or not ("viscosity" in n or "shear" in n):
        raise ValueError("the table needs a shear rate, and a viscosity or shear stress")
    g = np.array(n["rate"])
    with np.errstate(divide="ignore", invalid="ignore"):
        eta = np.array(n["viscosity"]) if "viscosity" in n else np.array(n["shear"]) / g
    ok = (g > 0) & (eta > 0) & np.isfinite(eta)
    if not ok.all():
        notes.append(f"{int((~ok).sum())} rows with a rate or viscosity of zero or less left out")
    temp = np.array(n["temp"])[ok] if "temp" in n else None
    g, eta = g[ok], eta[ok]
    if len(g) > 3000:
        i = _thin(len(g), 3000)
        g, eta, temp = g[i], eta[i], temp[i] if temp is not None else None
    if len(g) < 4:
        raise ValueError("at least 4 points are needed")
    levels = sorted({round(float(x), 1) for x in temp}) if temp is not None else []
    if len(levels) > 12:
        raise ValueError("at most 12 temperatures; round them to the set value")
    many = len(levels) > 1
    ref = levels[len(levels) // 2] if levels else 0.0
    warm = temp if many else None
    kind = a.shift if many else ""
    if a.law != "auto":
        law = flow.BY_KEY[a.law]
        if len(g) < len(law.names) + 2 + (2 if many else 0):
            raise ValueError("too few points for this law")
    try:
        if a.law == "auto":
            found = flow.fit_all(g, eta, warm, ref, kind)
        else:
            found = [flow.fit(law, g, eta, warm, ref, kind)]
    except (ValueError, ArithmeticError, np.linalg.LinAlgError) as exc:
        if isinstance(exc, budget.TooLong):
            raise
        raise ValueError("the laws cannot be fitted to these data: check the columns, or take "
                         "another law or temperature shift") from exc  # fmt: skip
    r = found[0]
    law = flow.BY_KEY[r["key"]]
    if r["rms"] > 0.5:
        raise ValueError(f"no flow law fits these data (off by {100 * r['rms']:.0f}% at best): "
                         "check the columns and units")  # fmt: skip

    def at(rate: Any, t_c: float) -> Any:
        s = float(flow.shift(np.array([t_c]), ref, kind, r["q"])[0]) if many else 0.0
        return law.eta(np.asarray(rate, dtype=float) * math.exp(s), r["p"]) * math.exp(s)

    asked_t = a.temp_c if a.temp_c is not None and many else ref
    if many and kind == "wlf" and r["q"][1] + asked_t - ref <= 1:
        raise ValueError("this temperature is outside the range of the WLF law")
    asked = float(at(np.array([a.rate]), asked_t)[0])
    x = np.geomspace(g.min(), g.max(), 90)
    lines = [
        {"temp_c": lv if levels else None, "rate": _list(x), "pa_s": _list(at(x, lv))}
        for lv in (levels or [0.0])
    ]
    i = _thin(len(g), 600)
    v = {k: {"value": q[0], "err": q[1]} for k, q in r["values"].items()}
    thin = float(at(np.array([g.min()]), ref)[0] / at(np.array([g.max()]), ref)[0])
    data = {
        "law": law.key, "values": v, "rms": r["rms"], "asked_pa_s": asked, "asked_rate": a.rate,
        "asked_temp_c": asked_t if levels else None, "ref_c": ref if many else None,
        "shift": kind or None, "ea_kj": float(r["q"][0]) if kind == "arrhenius" else None,
        "ea_err": 1.96 * float(r["q_err"][0]) if kind == "arrhenius" else None,
        "c1": float(r["q"][0]) if kind == "wlf" else None,
        "c2": float(r["q"][1]) if kind == "wlf" else None, "thinning": thin,
        "eta0": v.get("eta0", {}).get("value"), "tau0": v.get("tau0", {}).get("value"),
        "n": v["n"]["value"] if "n" in v else (1 - v["m"]["value"] if "m" in v else None),
        "points": {"rate": _list(g[i]), "pa_s": _list(eta[i]),
                   "temp_c": _list(temp[i]) if temp is not None else None},
        "lines": lines, "temps": levels, "example": not own, "notes": notes,
        "laws": [{"key": q["key"], "rms": q["rms"], "worse": q["aicc"] - r["aicc"]} for q in found],
    }  # fmt: skip
    unit = {"eta0": "Pa·s", "eta": "Pa·s", "tau0": "Pa", "lam": "s", "k": "Pa·sⁿ"}
    parts = ", ".join(f"{k} {_say(q['value'])} {unit.get(k, '')}".strip() for k, q in v.items())
    text = "" if own else SHOWN
    text += (
        f"Best described by the {LAW_NAMES[law.key]} law: {parts}; off by {100 * r['rms']:.1f}%. "
    )
    if r["rms"] > 0.1:
        text += "That is a poor fit: do not trust values between the points. "
    text += (
        f"The viscosity falls {_say(thin)} times over the measured rates. "
        if thin > 1.15
        else (f"It rises {_say(1 / thin)} times with the rate. " if thin < 0.87 else
              "It hardly depends on the rate. ")
    )  # fmt: skip
    if kind == "arrhenius":
        text += f"Activation energy {_say(data['ea_kj'])} kJ/mol. "
    elif kind == "wlf":
        text += f"WLF C1 {_say(data['c1'])}, C2 {_say(data['c2'])} K at {ref:g} °C. "
    where = f" and {asked_t:g} °C" if levels else ""
    text += f"At {a.rate:g} 1/s{where}: {_say(asked)} Pa·s. "
    if not g.min() / 1.01 <= a.rate <= g.max() * 1.01:
        text += "This rate lies outside the measured range: a guess. "
    if many and not levels[0] <= asked_t <= levels[-1]:
        text += "This temperature lies outside the measured range: a guess. "
    if a.temp_c is not None and not many:
        text += "One temperature only: nothing can be said about others. "
    if data["eta0"] and data["eta0"] > 1.5 * float(eta.max()) and not many:
        text += "The flat part at low rates was not measured: eta0 is a guess. "
    if data["tau0"] and float((g * eta).min()) > 3 * data["tau0"]:
        text += "The yield stress lies far below the measured stresses: a guess. "
    if len(found) > 1 and found[1]["aicc"] - r["aicc"] < 2:
        text += f"The {LAW_NAMES[found[1]['key']]} law fits about as well. "
    return data, text + _notes(notes)


# ---- melt through a channel, cooling


class ProcessArgs(Args):
    polymer: Key = "pp"
    melt_c: Num | None = _f(60, 420, None, "none: usual temperature")
    shape: Literal["pipe", "slit"] = "pipe"
    size_mm: Num = _f(0.05, 100, 2.0, "diameter, or height of a slit")
    width_mm: Num = _f(0.5, 5000, 50.0, "of a slit")
    length_mm: Num = _f(0.1, 5000, 20.0)
    flow_cm3_s: Num = _f(1e-6, 5000, 1.0)
    wall_mm: Num = _f(0.1, 50, 2.0, "thickness of the moulded part, for the cooling time")


def _process(a: ProcessArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.testlab import flow

    p = _of(flow.P_BY_KEY, a.polymer, "polymer")
    t = a.melt_c if a.melt_c is not None else float(p.ref_c)
    if t <= p.freeze_c:
        raise ValueError(f"{p.name} is solid at {t:g} °C: take more than {p.freeze_c:g} °C")
    if a.shape == "slit" and a.width_mm < 5 * a.size_mm:
        raise ValueError("a slit must be at least 5 times as wide as it is high")
    eta = p.eta(t)
    size, length, width = a.size_mm / 1e3, a.length_mm / 1e3, a.width_mm / 1e3
    flow_m = a.flow_cm3_s / 1e6
    r = flow.die(eta, a.shape, size, length, flow_m, width)
    if r["dp"] > 5e8:
        raise ValueError(f"this would need {r['dp'] / 1e5:.2g} bar; machines reach about 2000 bar")
    heat = r["dp"] / p.rho / p.cp
    cool = flow.cooling(p, a.wall_mm / 1e3, t)
    flows = np.geomspace(flow_m / 30, flow_m * 30, 25)
    bars = [flow.die(eta, a.shape, size, length, float(q), width)["dp"] / 1e5 for q in flows]
    walls = np.linspace(0.25, 2.0, 15) * a.wall_mm
    g = np.geomspace(1e-2, 1e5, 60)
    rough = r["wall"] > 1e5
    data = {
        "name": p.name, "melt_c": t, "bar": r["dp"] / 1e5, "wall_kpa": r["wall"] / 1e3,
        "wall_rate": r["wall_rate"], "wall_pa_s": r["wall"] / r["wall_rate"],
        "mean_m_s": r["mean"], "peak": float(r["speed"][0]) / r["mean"], "heat_k": heat,
        "cool_s": cool, "mould_c": p.mould_c, "out_c": p.out_c, "rough": rough,
        "short": length < 10 * size,
        "profile": {"y": _list(r["y"]), "m_s": _list(r["speed"])},
        "sweep": {"cm3_s": _list(flows * 1e6), "bar": _list(bars)},
        "cooling": {"mm": _list(walls),
                    "s": _list(flow.cooling(p, float(w) / 1e3, t) for w in walls)},
        "curve": {"rate": _list(g), "pa_s": _list(eta(g))},
    }  # fmt: skip
    text = (
        f"{p.name} at {t:g} °C: {_say(r['dp'] / 1e5)} bar for {_say(a.flow_cm3_s)} cm³/s; at the "
        f"wall {_say(r['wall_rate'])} 1/s, {_say(data['wall_kpa'])} kPa and "
        f"{_say(data['wall_pa_s'])} Pa·s. The friction warms the melt by up to {_say(heat)} K. "
        f"A {a.wall_mm:g} mm part can be taken out after about {_say(cool)} s in a mould of "
        f"{p.mould_c:g} °C. "
    )
    if rough:
        text += "Above about 100 kPa at the wall many melts come out rough. "
    if data["short"]:
        text += "Short channel: the entrance, left out here, adds much of the pressure. "
    if heat > 20:
        text += "So much heat thins the melt: the real pressure is lower. "
    if t > p.ref_c + 60:
        text += "Far above the usual temperature: the polymer can decompose and give off fumes. "
    return data, text + TYPICAL


# ---- fibre spinning


class MeltSpinArgs(Args):
    polymer: Key = "pet"
    melt_c: Num | None = _f(60, 420, None, "none: usual temperature")
    hole_mm: Num = _f(0.05, 5, 0.3)
    g_min: Num = _f(1e-4, 100, 1.5, "melt through one hole, g/min")
    speed_m_min: Num = _f(1, 8000, 1000.0, "winding speed")
    length_m: Num = _f(0.05, 20, 3.0, "hole to winder")
    air_c: Num = _f(-30, 150, 20.0)
    cross_m_s: Num = _f(0, 5, 0.3, "cooling air across the thread")


def _melt_spin(a: MeltSpinArgs) -> tuple[dict[str, Any], str]:
    from vector.testlab import flow, spin

    p = _of(flow.P_BY_KEY, a.polymer, "polymer")
    t = a.melt_c if a.melt_c is not None else float(p.ref_c)
    if t <= p.freeze_c + 5:
        raise ValueError(f"{p.name} is solid at {t:g} °C")
    if a.air_c >= p.freeze_c:
        raise ValueError("the air is too warm: the thread never becomes solid")
    kg_s = a.g_min / 60000
    r = spin.melt(p, t, a.hole_mm / 1e3, kg_s, a.speed_m_min / 60, a.length_m, a.air_c, a.cross_m_s)
    dtex = kg_s / (a.speed_m_min / 60) * 1e7
    i = _thin(len(r["z"]), 161)
    solid = r["freeze"] is not None
    fast = a.speed_m_min > 3500
    slack = r["slack"]
    end_um = 1e6 * (math.sqrt(4 * kg_s / (a.speed_m_min / 60) / spin.SOLID[p.key] / math.pi)
                    if solid else float(r["d"][-1]))  # fmt: skip
    data = {
        "name": p.name, "melt_c": t, "d_um": end_um, "slack": slack, "dtex": dtex,
        "ratio": r["ratio"], "freeze_m": r["freeze"], "freeze_c": p.freeze_c,
        "end_c": float(r["t"][-1]), "force_mn": float(r["force"][-1]) * 1e3,
        "stress_mpa": float(r["stress"][-1]) / 1e6, "hole_m_s": r["v0"], "solid": solid,
        "limit_ratio": spin.RESONANCE, "fast": fast,
        "line": {"m": _list(r["z"][i]), "um": _list(r["d"][i] * 1e6),
                 "m_min": _list(r["v"][i] * 60), "c": _list(r["t"][i]),
                 "mpa": _list(r["stress"][i] / 1e6)},
    }  # fmt: skip
    text = (
        f"{p.name} at {t:g} °C through a {a.hole_mm:g} mm hole, {a.g_min:g} g/min, wound at "
        f"{a.speed_m_min:g} m/min: fibre of {_say(data['d_um'])} µm ({_say(dtex)} dtex), drawn "
        f"{_say(r['ratio'])} times"
    )
    text += (
        ". Its own weight draws it: the winder does not pull, the thread hangs slack and swings. "
        "Wind faster, or shorten the way. "
        if slack
        else f", pulled with {_say(data['force_mn'])} mN ({_say(data['stress_mpa'])} MPa). "
    )
    text += (
        f"It is solid ({p.freeze_c:g} °C) {_say(r['freeze'])} m below the hole. "
        if solid
        else f"It is still {data['end_c']:.0f} °C at the winder: too soft, threads stick. "
    )
    if r["ratio"] > spin.RESONANCE and not solid:
        text += "Drawn more than 20 times without becoming solid, the thickness starts to pulse. "
    if fast:
        text += "At this speed fibres crystallise while drawn: not in this model. "
    return data, text + TYPICAL


class DrySpinArgs(Args):
    solvent: Key = "acetone"
    solid: Num = _f(0.02, 0.8, 0.25, "mass share of polymer in the solution")
    d_um: Num = _f(2, 1000, 100.0, "thread after the hole, before drying")
    speed_m_min: Num = _f(1, 2000, 200.0)
    air_c: Num = _f(0, 250, 80.0)
    start_c: Num = _f(0, 150, 25.0)
    diffusion: Num = _f(1e-14, 1e-8, 1e-10, "solvent in the thread, m²/s: rules thick threads")
    chi: Num = _f(-1, 2, 0.45, "Flory-Huggins parameter")
    cross_m_s: Num = _f(0, 5, 0.5)
    humid: Num = _f(0, 0.95, 0.0, "solvent in the air, share of saturation")
    left: Num = _f(0.005, 0.3, 0.05, "solvent share at which it counts as dry")


def _dry_spin(a: DrySpinArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.testlab import spin

    s = _of(spin.S_BY_KEY, a.solvent, "solvent")
    boil = s.b / (s.a - math.log10(760)) - s.c
    if a.left >= 1 - a.solid:
        raise ValueError("the solution is already drier than asked")
    v = a.speed_m_min / 60
    r = spin.dry(s, a.solid, a.d_um / 1e6, v, a.air_c, a.start_c, a.diffusion, a.chi, a.cross_m_s,
                 a.humid, a.left)  # fmt: skip
    dry = r["dry_s"]
    skin = float((r["core"] - r["skin"]).max())
    # vapour pressure of the core (Flory-Huggins) against that of the air
    core = r["core"] / s.rho / (r["core"] / s.rho + (1 - r["core"]) / 1300)
    act = core * np.exp((1 - core) + a.chi * (1 - core) ** 2)
    bubbles = any(q * s.pressure(float(t)) > 101325 for q, t in zip(act, r["t"], strict=True))
    burns = s.key != "water"
    data = {
        "name": s.name, "boil_c": boil, "dry_s": dry, "dry_m": dry * v if dry else None,
        "end_um": float(r["d"][-1]) * 1e6, "final_um": r["final_d"] * 1e6,
        "coldest_c": float(r["t"].min()), "left": float(r["wet"][-1]), "skin": skin,
        "bubbles": bubbles, "burns": burns,
        "line": {"s": _list(r["time"]), "m": _list(r["time"] * v), "wet": _list(r["wet"]),
                 "skin": _list(r["skin"]), "core": _list(r["core"]), "c": _list(r["t"]),
                 "um": _list(r["d"] * 1e6)},
    }  # fmt: skip
    text = (
        f"{100 * a.solid:g}% polymer in {s.name}, {a.d_um:g} µm thread in air of {a.air_c:g} °C: "
    )
    text += (
        f"dry ({100 * a.left:g}% left) after {_say(dry)} s, {_say(dry * v)} m; it shrinks to "
        f"{_say(data['end_um'])} µm. "
        if dry
        else f"not dry after {_say(r['end_s'])} s, {100 * data['left']:.0f}% solvent left. "
    )
    text += f"Its lowest temperature on the way is {data['coldest_c']:.0f} °C. "
    if skin > 0.2:
        text += "The skin dries long before the core: the fibre can wrinkle or become hollow. "
    if bubbles:
        text += f"The solvent can boil inside (from {boil:.0f} °C when pure): bubbles. "
    if burns:
        text += (
            f"Vapour of {s.name} burns and is harmful: only with extraction, no flames or sparks. "
        )
    return data, text + "Diffusion rules the result and must be measured. " + TYPICAL


# ---- joints


class PeelArgs(Args):
    csv: Csv = ""
    width_mm: Num = _f(1, 500, 25.0)
    kind: Literal["strap", "t"] = Field("strap", description="strap at an angle, or T peel")
    angle: Num = _f(30, 180, 180.0, "of a strap")
    skip_mm: Num = _f(0, 500, 25.0, "travel left out at the start")


def _peel_example() -> str:
    import numpy as np

    rng, x = np.random.default_rng(4), np.arange(0, 175, 0.5)
    f = 62 * np.minimum(x / 9, 1) * (1 + 0.05 * np.sin(x / 2.3)) + rng.normal(0, 1.2, len(x))
    rows = [f"{a:.1f},{max(b, 0):.2f}" for a, b in zip(x, f, strict=True)]
    return "\n".join(["travel (mm),force (N)", *rows])


def _peel(a: PeelArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.testlab import bond
    from vector.testlab import table as tb

    own = bool(a.csv.strip())
    t = tb.read(a.csv if own else _peel_example(), [tb.SPECIMEN, tb.TRAVEL, tb.LOAD],
                ("travel", "force"))  # fmt: skip
    if not {"travel", "force"} <= set(t.numbers):
        raise ValueError("the table needs a travel and a force column")
    x, f = np.array(t.numbers["travel"]), np.array(t.numbers["force"])
    named = tb.groups(t, "specimen")
    if len(named) > 30:
        raise ValueError("at most 30 specimens")
    rows: list[dict[str, Any]] = []
    curves: list[dict[str, Any]] = []
    for name, i in named:
        r = bond.peel(x[i], f[i], a.width_mm, a.angle, a.skip_mm, a.kind)
        j = _thin(len(r["x"]), 300)
        curves.append({"name": name, "mm": _list(r.pop("x")[j]), "n": _list(r.pop("f")[j])})
        rows.append({"name": name, **r})
    v = [float(r["n_mm"]) for r in rows]
    mean, sd = float(np.mean(v)), float(np.std(v, ddof=1)) if len(v) > 1 else None
    travel = min(r["used_to"] - r["used_from"] for r in rows)
    sticks = sum(bool(r["sticks"]) for r in rows)
    data = {
        **{k: float(np.mean([float(r[k]) for r in rows]))
           for k in ("mean_n", "sd_n", "least_n", "most_n", "g_j_m2", "swing")},
        "n_mm": mean, "between": sd, "count": len(rows), "used_mm": travel, "sticks": sticks > 0,
        "used_from": rows[0]["used_from"], "used_to": rows[0]["used_to"], "specimens": rows,
        "curves": curves, "example": not own, "notes": t.notes,
    }  # fmt: skip
    text = "" if own else SHOWN
    text += f"Peel strength {_say(mean)} N/mm"
    text += f" (standard deviation {_say(sd)}, {len(rows)} specimens)" if sd is not None else ""
    text += (
        f" over {_say(travel)} mm, between {_say(data['least_n'])} and {_say(data['most_n'])} N; "
        f"energy {_say(data['g_j_m2'])} J/m² of bond when the strips themselves only bend "
        "elastically. "
    )
    if sticks:
        text += "The force jumps up and down: the peeling sticks and slips, give the range too. "
    if travel < 100:
        text += "Standards average at least 100 mm. "
    return data, text + _notes(t.notes)


#: E in GPa, yield or strength in MPa
SHEETS = {
    "al6061": ("aluminium 6061-T6", 69.0, 276.0),
    "al2024": ("aluminium 2024-T3", 73.0, 325.0),
    "steel": ("mild steel", 206.0, 250.0), "stainless": ("stainless steel 304", 193.0, 215.0),
    "ti64": ("titanium Ti-6Al-4V", 114.0, 880.0),
    "cfrp": ("carbon laminate, quasi-isotropic", 54.0, 500.0),
    "gfrp": ("glass laminate", 20.0, 250.0), "pc": ("polycarbonate", 2.3, 62.0),
    "abs": ("ABS", 2.2, 42.0), "wood": ("birch plywood", 9.0, 40.0),
}  # fmt: skip


class LapArgs(Args):
    glue: Key = "epoxy_tough"
    sheet1: Key = "al6061"
    sheet2: Key = "al6061"
    t1_mm: Num = _f(0.1, 50, 1.6)
    t2_mm: Num = _f(0.1, 50, 1.6)
    overlap_mm: Num = _f(1, 500, 12.5)
    width_mm: Num = _f(1, 2000, 25.0)
    line_mm: Num | None = _f(0.01, 10, None, "glue thickness; none: usual")
    load_n: Num = _f(0.1, 1e7, 2000.0)
    double: bool = Field(False, description="sheet 2 held between two sheets 1")


def _lap(a: LapArgs) -> tuple[dict[str, Any], str]:
    from vector.testlab import bond

    glue = _of(bond.G_BY_KEY, a.glue, "glue")
    one, two = _of(SHEETS, a.sheet1, "sheet"), _of(SHEETS, a.sheet2, "sheet")
    line = a.line_mm or glue.line
    r = bond.lap(glue, a.load_n, a.overlap_mm / 1e3, a.width_mm / 1e3, one[1] * 1e9, a.t1_mm / 1e3,
                 two[1] * 1e9, a.t2_mm / 1e3, line / 1e3, one[2] * 1e6, two[2] * 1e6,
                 a.double)  # fmt: skip
    reserve = r["holds_n"] / a.load_n
    data = {
        "name": glue.name, "line_mm": line, "mean_mpa": r["mean"] / 1e6,
        "shear_mpa": r["shear"] / 1e6, "peel_mpa": r["peel"] / 1e6, "peak": r["peak"],
        "sheet1_mpa": r["sheet1"] / 1e6, "sheet2_mpa": r["sheet2"] / 1e6, "holds_n": r["holds_n"],
        "ends_n": r["ends_n"], "full_n": r["full_n"], "sheet_n": r["sheet_n"], "weak": r["weak"],
        "tough": r["tough"], "reserve": reserve, "limit_shear": glue.shear,
        "limit_peel": glue.pull,
        "along": {"mm": _list(r["x"] * 1e3 + a.overlap_mm / 2), "shear": _list(r["tau"] / 1e6),
                  "peel": _list(r["sigma"] / 1e6)},
        "sweep": {"mm": _list(r["sizes"] * 1e3), "n": _list(r["sweep"])},
    }  # fmt: skip
    text = (
        f"{'Double' if a.double else 'Single'} lap of {one[0]} and {two[0]} with {glue.name}, "
        f"{a.overlap_mm:g} × {a.width_mm:g} mm: at {_say(a.load_n)} N {_say(data['mean_mpa'])} MPa "
        f"shear on average, {_say(data['shear_mpa'])} MPa at the ends"
    )
    text += "" if a.double else f", {_say(data['peel_mpa'])} MPa peeling"
    text += (
        f". The {'sheet starts to yield' if r['weak'] == 'sheet' else 'glue gives way'} at about "
        f"{_say(r['holds_n'])} N in a short test. "
    )
    if r["weak"] == "sheet":
        text += "It can carry more until it breaks, but the sheet bends for good. "
    if not r["tough"]:
        text += "This glue is brittle: the ends decide, a longer overlap adds little. "
    elif r["ends_n"] < 0.8 * r["full_n"]:
        text += f"The glue starts to yield at the ends from {_say(r['ends_n'])} N. "
    if reserve < 1:
        text += "That is less than this load. "
    elif reserve < 3:
        text += "Less than 3 times the load: little for a glued joint. "
    return data, text + (
        "Holds for clean, prepared surfaces; ageing, water, heat and lasting load lower it. "
        + TYPICAL
    )


# ---- behaviour in time


class AgeingArgs(Args):
    csv: Csv = ""
    limit: Num = _f(0.05, 0.95, 0.5, "share of the first value at which the part is worn out")
    use_c: Num = _f(-60, 400, 40.0, "temperature of use")
    kind: Literal["auto", "zero", "first", "root"] = Field(
        "auto", description="course of the loss: even, first order, or with the root of time"
    )


COURSES = {"zero": "evenly", "first": "by a constant share", "root": "with the root of time"}


def _span(h: float) -> str:
    if h >= 8766:
        return f"{_say(h / 8766)} years"
    return f"{_say(h)} h" if h < 1000 else f"{_say(h / 24)} days"


def _ageing(a: AgeingArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.testlab import age
    from vector.testlab import table as tb

    own = bool(a.csv.strip())
    t = tb.read(a.csv if own else age.example(), [tb.TEMP, tb.TIME, tb.PROPERTY],
                ("temp", "time", "value"))  # fmt: skip
    if set(t.numbers) != {"temp", "time", "value"}:
        raise ValueError("the table needs temperature, time and a property (value or strength)")
    temp, time = np.array(t.numbers["temp"]), np.array(t.numbers["time"]) / 3600
    # an oven that drifts by some tenths of a degree is one temperature
    order = np.argsort(temp)
    for run_ in np.split(order, np.nonzero(np.diff(temp[order]) > 1.0)[0] + 1):
        temp[run_] = round(float(temp[run_].mean()), 2)
    if len({round(float(x), 2) for x in temp}) > 20:
        raise ValueError("at most 20 temperatures")
    r = age.analyse(temp, time, np.array(t.numbers["value"]), a.limit, a.use_c, a.kind)
    curves = []
    for level, life, (x, y) in zip(r["levels"], r["lives"], r["curves"], strict=True):
        h = np.linspace(0, max(float(x.max()), 1e-9), 60)
        curves.append({"temp_c": level, "h": _list(x), "share": _list(y), "line_h": _list(h),
                       "line": _list(age.course(r["kind"], a.limit, life, h))})  # fmt: skip
    span = np.linspace(min(a.use_c, r["levels"][0]) - 5, r["levels"][-1] + 5, 60)
    b, c = r["b"], r["c"]
    line = np.exp(np.clip(c + b / (span + 273.15), -300, 300))
    far = r["levels"][0] - a.use_c
    data = {
        "life_h": r["life"], "life_years": r["life"] / 8766, "low_h": r["low"], "high_h": r["high"],
        "ea_kj": r["ea"], "ea_err": r["ea_err"], "r2": r["r2"], "kind": r["kind"],
        "rms": r["rms"], "levels": r["levels"], "lives_h": r["lives"], "seen": r["seen"],
        "bends": r.get("bends"), "far_k": far, "limit": a.limit, "use_c": a.use_c,
        "tried": r["tried"], "curves": curves,
        "arrhenius": {"c": _list(span), "log_h": _list(np.log10(line))},
        "example": not own, "notes": t.notes,
    }  # fmt: skip
    text = "" if own else SHOWN
    text += (
        f"The property is lost {COURSES[r['kind']]}; {100 * a.limit:g}% are left after "
        f"about {_span(r['life'])} at {a.use_c:g} °C (activation energy {_say(r['ea'])} kJ/mol). "
    )
    if r["low"] is not None:
        text += f"95% range of the line alone: {_span(r['low'])} to {_span(r['high'])}. "
    else:
        text += "Two temperatures only: no range can be given, a third is needed. "
    if r["ea"] <= 0 or (r["ea_err"] is not None and r["ea"] < r["ea_err"]):
        text += "It is not shown that it ages faster when hot: do not use this life. "
    if r["rms"] > 0.1:
        text += "The points lie far from these courses: do not use this life. "
    if r["peak"] > 1.1:
        text += (
            f"The property first rises, to {100 * r['peak']:.0f}%: another process runs as well. "
        )
    if a.use_c > r["levels"][-1] + 5:
        text += "The use is hotter than every test: other processes can start, a guess. "
    if far > 25:
        text += (
            f"The use lies {far:.0f} K below the coldest test: more than the 25 K standards allow. "
        )
    if not all(r["seen"]):
        text += "Not every test ran until the limit: these lives are extended by calculation. "
    if r.get("bends"):
        text += "The line bends: another process may rule when cooler. "
    return data, text + "Light, water and load are not in it. " + _notes(t.notes)


class RelaxArgs(Args):
    csv: Csv = ""
    hours: Num = _f(1e-4, 1e6, 24.0, "time asked for")
    stress_mpa: Num = _f(0, 1000, 1.0, "constant stress, for the creep")


def _relax(a: RelaxArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.testlab import relax as rx
    from vector.testlab import table as tb

    own = bool(a.csv.strip())
    t = tb.read(
        a.csv if own else rx.example(), [tb.TIME, tb.MODULUS, tb.SIGMA], ("time", "modulus")
    )
    y = t.numbers.get("modulus") or t.numbers.get("stress")
    if "time" not in t.numbers or not y:
        raise ValueError("the table needs a time and a relaxation modulus")
    if "modulus" not in t.numbers:
        raise ValueError("divide the stress by the constant strain first and call it modulus")
    x, e = np.array(t.numbers["time"]), np.array(y)
    r = rx.fit(x, e)
    first, last = float(x[x > 0].min()), float(x.max())
    grid = np.geomspace(first, last, 120)
    back, comply = rx.relax(r, grid), rx.creep(r, grid)
    w = np.geomspace(1 / last, 1 / first, 90)
    stored, lost = rx.swing(r, w)
    fine = np.geomspace(1 / last, 1 / first, 3000)
    s1, l1 = rx.swing(r, fine)
    ask = np.array([a.hours * 3600])
    e_at, j_at = float(rx.relax(r, ask)[0]), float(rx.creep(r, ask)[0])
    i = _thin(len(x), 400)
    damp = lost / stored
    top = int(np.argmax(l1 / s1))
    out = ask[0] > last * 1.01
    data = {
        "start_mpa": r["start"], "rest_mpa": r["rest"], "rms": r["rms"], "at_mpa": e_at,
        "kept": e_at / r["start"], "creep_pct": 100 * j_at * a.stress_mpa,
        "creep_factor": j_at * r["start"], "outside": bool(out),
        "damping": float(l1[top] / s1[top]),
        "damping_hz": float(fine[top]) / 2 / math.pi, "tau_s": _list(r["tau"]),
        "parts_mpa": _list(r["parts"]),
        "points": {"log_s": _list(np.log10(np.maximum(x[i], first))), "mpa": _list(e[i])},
        "line": {"log_s": _list(np.log10(grid)), "mpa": _list(back),
                 "creep": _list(100 * a.stress_mpa * comply)},
        "swing": {"log_hz": _list(np.log10(w / 2 / math.pi)), "stored": _list(stored),
                  "lost": _list(lost), "damp": _list(damp)},
        "example": not own, "notes": t.notes,
    }  # fmt: skip
    text = "" if own else SHOWN
    count = len(r["tau"])
    if count and float(np.std(e) / np.mean(e)) < 1.5 * r["rms"]:
        text += "Hardly any relaxation: the loss is no larger than the scatter. "
    if not count:
        text += "No relaxation can be seen: the stiffness stays the same within the scatter. "
    text += (
        f"Springs and dampers with {count} time{'' if count == 1 else 's'}, off by "
        f"{100 * r['rms']:.1f}%: the "
        f"stiffness falls from {_say(r['start'])} to {_say(e_at)} MPa in {_say(a.hours)} h. Under "
        f"a constant {a.stress_mpa:g} MPa it stretches by {_say(data['creep_pct'])}% in that time. "
        f"Most damping (tan δ {_say(data['damping'])}) near {_say(data['damping_hz'])} Hz. "
    )
    if r["rms"] > 0.025:
        text += "The points scatter or fit badly: damping and creep are rough. "
    if out:
        text += "This time was not measured: a guess. "
    return data, text + "Only for small strains and this temperature. " + _notes(t.notes)


# ---- experiments


class Factor(Args):
    name: Label
    low: Num = _f(-1e12, 1e12)
    high: Num = _f(-1e12, 1e12)
    unit: Annotated[str, AfterValidator(_plain)] = Field("", max_length=12)

    @model_validator(mode="after")
    def _rising(self) -> Factor:
        if self.high <= self.low:
            raise ValueError("high must be more than low")
        return self


class PlanArgs(Args):
    factors: list[Factor] = Field(
        default_factory=lambda: [
            Factor(name="temperature", low=190, high=230, unit="°C"),
            Factor(name="speed", low=20, high=60, unit="mm/s"),
            Factor(name="layer", low=0.1, high=0.3, unit="mm"),
        ],
        min_length=1,
        max_length=7,
    )
    design: Literal["full", "three", "fraction", "curve", "latin"] = Field(
        "full", description="all corners, three levels, a fraction, a curved surface, spread out"
    )
    test: Literal["general", "tensile", "peel", "lap", "viscosity", "ageing", "impact"] = "general"
    response: Label = "strength"
    differ: Num = _f(0.2, 10, 2.0, "smallest difference that matters, in standard deviations")
    repeats: int | None = Field(None, ge=1, le=50, description="none: from the difference")
    blocks: int = Field(1, ge=1, le=20, description="days, batches or operators")
    runs: int = Field(12, ge=4, le=100, description="settings of a latin plan")
    seed: int = Field(1, ge=0, le=1_000_000, description="of the random order")


def _setting(f: Factor, u: float) -> float:
    """Value at −1…1, rounded to a thousandth of the range at most, never outside it."""
    if abs(u) == 1:
        return f.high if u > 0 else f.low
    digits = 3 - math.floor(math.log10(f.high - f.low))
    return min(f.high, max(f.low, round(f.low + (u + 1) / 2 * (f.high - f.low), digits)))


def _plan(a: PlanArgs) -> tuple[dict[str, Any], str]:
    from vector.testlab import plan as pl

    k = len(a.factors)
    if len({f.name for f in a.factors}) < k:
        raise ValueError("two factors have the same name")
    if a.design == "three" and k > 4:
        raise ValueError("three levels of more than 4 factors are too many runs: use curve")
    x = pl.points(a.design, k, a.seed, a.runs)
    two = a.design in ("full", "fraction")
    terms = 1 + k + (k * (k - 1) // 2 if a.design == "full" and k > 1 else 0)
    chance = None
    if two:
        need, _ = pl.repeats(len(x), min(terms, len(x)), a.differ)
        times = a.repeats or need
        total = len(x) * times
        chance = pl.power(total // 2, total - min(terms, len(x)), a.differ)
    else:
        need, times = None, a.repeats or (1 if a.design in ("curve", "latin") else 2)
        total = len(x) * times
    if total > 300:
        raise ValueError(f"{total} runs are too many: ask for a larger difference, a fraction or "
                         "fewer repeats")  # fmt: skip
    if a.blocks > total // 2:
        raise ValueError("too many blocks for this number of runs")
    sheet: list[dict[str, Any]] = []
    for n, (i, rep, block) in enumerate(pl.order(len(x), times, a.blocks, a.seed), 1):
        values = [_setting(f, float(x[i][j])) for j, f in enumerate(a.factors)]
        sheet.append({"run": n, "block": block, "setting": i + 1, "repeat": rep + 1,
                      "values": values})  # fmt: skip
    mixed: dict[str, list[str]] = {}
    level = None
    if a.design == "fraction":
        level, raw = pl.aliases(k)
        names = dict(zip(pl.LETTERS, (f.name for f in a.factors), strict=False))

        def word(w: str) -> str:
            return " × ".join(names[c] for c in w)

        mixed = {word(w): [word(v) for v in vs] for w, vs in raw.items()}
    standard, steps, record, danger = pl.TESTS[a.test]
    heads = ["run", "block", "repeat"]
    heads += [f"{f.name} ({f.unit})" if f.unit else f.name for f in a.factors]
    lines = [[*heads, a.response]]
    for run in sheet:
        first = [str(run["run"]), str(run["block"]), str(run["repeat"])]
        lines.append([*first, *(f"{v:.12g}" for v in run["values"]), ""])
    csv = _sheet(lines)
    data = {
        "settings": len(x), "repeats": times, "needed": need, "total": total, "chance": chance,
        "resolution": level, "mixed": mixed, "sheet": sheet, "csv": csv,
        "factors": [f.model_dump() for f in a.factors], "coded": [_list(r) for r in x],
        "standard": standard, "steps": steps, "record": record, "danger": danger,
        "common": pl.COMMON, "checks": pl.checklist(len(x), times, a.blocks),
        "response": a.response,
    }  # fmt: skip
    often = "once" if times == 1 else f"{times} times"
    text = f"{len(x)} settings of {k} factor{'s' if k > 1 else ''}, {often} each: {total} runs"
    text += f" in {a.blocks} blocks" if a.blocks > 1 else ""
    text += ", in random order. "
    if chance is not None:
        text += (
            f"A difference of {a.differ:g} standard deviations is found with a chance of "
            f"{100 * chance:.0f}%. "
        )
        if chance < 0.8:
            text += "Less than the usual 80%: more repeats are needed. "
    if level == 3:
        text += "Single effects are mixed with pairs of factors in this fraction. "
    elif level and level > 4:
        text += "Single effects and pairs can be told apart, only from higher ones not. "
    elif level:
        text += "Pairs of factors are mixed with each other in this fraction. "
    if two and times == 1 and k > 2:
        text += "Without repeats a pair of factors shows only when it is large. "
    text += f"Method: {standard}. "
    if times < 3:
        text += "Fewer than 3 repeats say little about the scatter. "
    return data, text + "Standards named from memory: use the current edition."


GROUP = r"group|specimen|sample|series|batch|lab|material|treatment|مجموعة|عينة|مختبر|دفعة"


class CompareArgs(Args):
    csv: Csv = ""
    labs: bool = Field(False, description="the groups are laboratories or operators testing the "
                       "same material: repeatability and reproducibility")  # fmt: skip
    weibull: bool = Field(False, description="strength of brittle parts: chance of failure")


def _compare_example() -> str:
    import numpy as np

    rng, rows = np.random.default_rng(8), ["group,strength (MPa)"]
    for name, mean, sd in (("untreated", 14.2, 1.3), ("sanded", 19.0, 1.2), ("primed", 20.1, 1.0)):
        rows += [f"{name},{v:.2f}" for v in rng.normal(mean, sd, 6)]
    return "\n".join(rows)


def _compare(a: CompareArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.testlab import compare as cp
    from vector.testlab import table as tb

    own = bool(a.csv.strip())
    group = tb.Column("group", GROUP, {}, text=True)
    t = tb.read(a.csv if own else _compare_example(), [group, tb.PROPERTY], ("value",))
    if "value" not in t.numbers:
        raise ValueError("the table needs a column value (or strength, result)")
    v = np.array(t.numbers["value"])
    named = tb.groups(t, "group")
    if len(named) > 20:
        raise ValueError("at most 20 groups")
    gs = [v[i] for _, i in named]
    names = [n for n, _ in named]
    if any(len(g) < 2 for g in gs):
        raise ValueError("each group needs at least 2 results")
    rows = [{"name": n, **cp.describe(g), "values": _list(g[_thin(len(g), 100)])}
            for n, g in zip(names, gs, strict=True)]  # fmt: skip
    data: dict[str, Any] = {"groups": rows, "f": None, "p": None, "pairs": [], "precision": None,
                            "weibull": None, "example": not own, "notes": t.notes}  # fmt: skip
    text = "" if own else SHOWN
    text += "; ".join(f"{r['name']}: {_say(r['mean'])} ± {_say(r['sd'])} ({r['n']})"
                      for r in rows[:8]) + " (mean ± standard deviation, number). "  # fmt: skip
    if len(gs) > 1:
        f, p = cp.welch(gs)
        pairs = cp.pairs(gs)
        for q in pairs:
            q["a"], q["b"] = names[q["a"]], names[q["b"]]
        data |= {"f": f, "p": p, "pairs": pairs}
        real = [q for q in pairs if q["holm"] < 0.05]
        if real:
            text += "Real differences: " + "; ".join(
                f"{q['b']} − {q['a']} = {_say(q['diff'])} ({_say(q['low'])} to {_say(q['high'])}, "
                f"{_p(q['holm'])})" for q in real[:6]) + ". "  # fmt: skip
        else:
            text += f"No difference is shown ({_p(p)}); that does not prove they are equal. "
        if a.labs:
            pr = cp.precision(gs)
            data["precision"] = pr
            text += (
                f"Repeatability limit r {_say(pr['r'])}, reproducibility limit R "
                f"{_say(pr['big_r'])}: two results differ by more only once in 20 times. "
            )
            if len(gs) < 8:
                text += "ISO 5725 asks for at least 8 laboratories. "
    elif a.labs:
        raise ValueError("give at least two laboratories")
    if a.weibull:
        found = []
        for n, g in zip(names, gs, strict=True):
            if len(g) < 5:
                raise ValueError("the Weibull line needs at least 5 results in each group")
            w, s = cp.weibull(g), np.sort(g)
            chance = (np.arange(1, len(s) + 1) - 0.5) / len(s)
            found.append({"name": n, **w, "mpa": _list(s), "chance": _list(chance)})
            text += (
                f"Weibull {n}: m {_say(w['m'])}, scale {_say(w['scale'])}, one in 100 breaks "
                f"below {_say(w['one_percent'])}. "
            )
        data["weibull"] = found
        if min(len(g) for g in gs) < 30:
            text += "Fewer than 30 parts: the shape is uncertain. "
    return data, text + _notes(t.notes)


class EffectsArgs(Args):
    csv: Csv = ""
    response: str = Field("", max_length=40, description="heading of the result; none: last column")


def _effects_example() -> str:
    import numpy as np

    rng, rows = (
        np.random.default_rng(12),
        ["temperature (C),speed (mm/s),layer (mm),strength (MPa)"],
    )
    for _ in range(2):
        for t in (190, 230):
            for s in (20, 60):
                for h in (0.1, 0.3):
                    y = 34 + 0.12 * (t - 210) - 0.09 * (s - 40) - 9 * (h - 0.2)
                    y -= 0.0035 * (t - 210) * (s - 40)
                    rows.append(f"{t},{s},{h},{y + rng.normal(0, 0.6):.2f}")
    return "\n".join(rows)


def _effects(a: EffectsArgs) -> tuple[dict[str, Any], str]:
    import re

    import numpy as np

    from vector.testlab import compare as cp
    from vector.testlab import table as tb

    own = bool(a.csv.strip())
    rows, comma = tb.split(a.csv if own else _effects_example())
    plain = [re.sub(r"[\[(].*", "", h).strip() for h in rows[0]]
    heads = tb.distinct(plain)
    if all(tb._number(c, comma) is not None for c in rows[0]):
        raise ValueError("the first row must hold the names of the factors and of the result")
    want = re.sub(r"[\[(].*", "", a.response).strip().lower()
    if want and want not in [h.lower() for h in plain]:
        raise ValueError(f"no column {tb.clean(want)!r}; there are: {', '.join(heads[:10])}")
    last = [h.lower() for h in plain].index(want) if want else len(heads) - 1
    leave = re.compile(r"^(run|order|repeat|setting|no\.?|#|notes?)$", re.I)
    group = re.compile(r"^(block|day|batch|operator)s?$", re.I)
    days = [i for i, h in enumerate(heads) if i != last and group.match(h)]
    left = [h for i, h in enumerate(heads) if i != last and leave.match(h)]
    use = [i for i, h in enumerate(heads)
           if i != last and i not in days and not leave.match(h)]  # fmt: skip
    if not 1 <= len(use) <= 7:
        raise ValueError("give 1 to 7 factor columns and one result")
    body, skipped = [], 0
    named: list[str] = []
    for cells in rows[1:]:
        got = [tb._number(cells[i], comma) if i < len(cells) else None for i in [*use, last]]
        if any(v is None for v in got):
            skipped += 1
        else:
            body.append([float(v or 0.0) for v in got])
            named.append(" / ".join(cells[i] if i < len(cells) else "" for i in days))
    if len(body) < 4:
        raise ValueError("at least 4 rows with numbers and a result are needed")
    if len(body) > 2000:
        raise ValueError("at most 2000 runs")
    m = np.array(body)
    names = [heads[i] for i in use]
    blocks = len(set(named)) if days else 0
    if blocks > 50:
        raise ValueError("at most 50 blocks")
    r = cp.effects(names, m[:, :-1], m[:, -1], named if days else None)
    # without any scatter rounding errors would count as effects
    floor = 1e-9 * max((abs(q["effect"]) for q in r["rows"]), default=0.0)
    sure = [q for q in r["rows"] if q["p"] < 0.05 and abs(q["effect"]) > floor]
    order = np.argsort(m[:, -1])
    best = m[int(order[-1])]
    notes = [f"{skipped} rows without a result left out"] if skipped else []
    if left:
        notes.append("not used: " + ", ".join(left))
    if blocks > 1 and not r["blocks"]:
        notes.append(", ".join(heads[i] for i in days) + " cannot be separated from the factors: "
                     "differences between them count as effects or scatter")  # fmt: skip
    data = {
        "rows": r["rows"], "mean": r["mean"], "s": r["s"], "df": r["df"], "r2": r["r2"],
        "mixed": r["mixed"], "names": names, "response": heads[last], "count": len(m),
        "best": {n: float(v) for n, v in zip(names, best[:-1], strict=True)},
        "best_value": float(best[-1]), "fit": _list(r["fit"][:400]), "measured": _list(m[:400, -1]),
        "z": [_list(q) for q in r["z"][:400]], "b": _list(r["b"]), "labels": r["labels"],
        "ranges": [[float(m[:, j].min()), float(m[:, j].max())] for j in range(len(names))],
        "example": not own, "notes": notes, "lack_p": r["lack_p"], "searched": r["searched"],
        "repeat_s": r["repeat_s"],
        "blocks": r["blocks"], "block_range": r["block_range"], "top": r["top"],
        "top_value": r["top_value"],
    }  # fmt: skip
    missed = r["lack_p"] is not None and r["lack_p"] < 0.05
    text = "" if own else SHOWN
    text += f"{len(m)} runs. "
    text += (
        "Effects that stand out from the scatter, from the lowest to the highest setting: "
        + "; ".join(
            f"{q['name']} {q['effect']:+.3g} ± {q['range']:.2g} ({_p(q['p'])})" for q in sure[:8]
        ) + ". "
        if sure
        else "" if missed
        else "No single effect stands out from the scatter. " if r["searched"] or r["mixed"]
        else "No effect is larger than the scatter. "
    )  # fmt: skip
    if any(str(q["name"]).endswith("²") for q in sure):
        text += "A square (²) tells how far both ends lie above the middle. "
    curved = any(str(n).endswith("²") for n in r["labels"])
    if missed and (curved or r["r2"] > 0.95) and sure:
        text += (
            f"A little more than the scatter of the repeats is left ({_p(r['lack_p'])}), small "
            "against these effects. "
        )
    elif missed:
        text += (
            f"The settings differ by more than their repeats explain ({_p(r['lack_p'])}): these "
            "effects miss something, such as a bend. Do not conclude from them; add settings "
            "between the ends. "
        )
    if r["blocks"]:
        text += (
            f"Differences between the {r['blocks']} blocks (up to {_say(r['block_range'])}) are "
            "taken out. "
        )
    if r["searched"]:
        text += (
            "Too few runs to test every pair of factors"
            + (" and every bend" if any(q.endswith("²") for q in r["searched"]) else "")
            + ": only one that stands out clearly is shown, a smaller one hides in the scatter. "
            "Repeat the plan to test them. "
        )
    if r["top"] and sure:
        told = {n for q in sure for n in str(q["name"]).rstrip("²").split(" × ")}
        text += (
            "Highest by this model: "
            + ", ".join(f"{k} {_say(v)}" for k, v in r["top"].items() if k in told)
            + f" with {_say(r['top_value'])}. "
        )
    text += f"Scatter {_say(r['s'])}, {100 * r['r2']:.3g}% of the spread explained. "
    if r["df"] < 3:
        text += "Very few spare runs: the ranges are wide, repeat the plan. "
    if r["mixed"]:
        text += "Cannot be separated with these runs: " + ", ".join(r["mixed"][:6]) + ". "
    return data, text + _notes(notes)


_TOOLS: list[tuple[str, str, str, type[Args], Model, float]] = [
    ("tensile", "Tensile test", "Stress-strain data (CSV): stiffness, yield, strength, elongation, "
     "toughness, kind of failure, several specimens.", TensileArgs, _tensile, 30.0),
    ("rheology", "Viscosity data", "Viscosity or shear stress over shear rate (CSV): best flow "
     "law, yield stress, thinning, temperature shift.", RheologyArgs, _rheology, 45.0),
    ("process", "Melt in a channel", "Polymer melt through a round or flat channel: pressure, wall "
     "stress, friction heat; cooling time of a part.", ProcessArgs, _process, 15.0),
    ("melt_spin", "Melt spinning", "Theory of melt spinning: thickness, temperature and stress of "
     "a fibre from the hole to the winder.", MeltSpinArgs, _melt_spin, 30.0),
    ("dry_spin", "Dry spinning", "Theory of dry spinning: how a thread of polymer solution loses "
     "its solvent in hot air.", DrySpinArgs, _dry_spin, 30.0),
    ("peel", "Peel test", "Peel data (CSV): mean force, strength per width, bond energy, "
     "stick-slip.", PeelArgs, _peel, 15.0),
    ("lap", "Lap joint", "Glued lap joint: shear and peel along the overlap, strength, best "
     "overlap.", LapArgs, _lap, 30.0),
    ("ageing", "Accelerated ageing", "Property over time at several temperatures (CSV): Arrhenius "
     "life at the temperature of use with its range.", AgeingArgs, _ageing, 15.0),
    ("relax", "Relaxation and creep", "Relaxation modulus over time (CSV): Prony series, creep, "
     "storage and loss modulus.", RelaxArgs, _relax, 15.0),
    ("plan", "Experiment plan", "Plan of an experiment: runs, repeats, random order, procedure, "
     "what to record, sheet for the results.", PlanArgs, _plan, 15.0),
    ("compare", "Compare groups", "Groups of results (CSV): means, real differences, precision "
     "between laboratories, Weibull strength.", CompareArgs, _compare, 15.0),
    ("effects", "Effects of factors", "Results of a plan (CSV): effect of each factor and pair "
     "with its range.", EffectsArgs, _effects, 15.0),
]  # fmt: skip

#: arguments of each tool, for the REST route
ARGS: dict[str, type[Args]] = {key: args for key, _, _, args, _, _ in _TOOLS}


def _scope(_a: Any, _ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [(CAP, None)]


def testlab_tools() -> list[Tool]:
    return [
        Tool(
            define(
                id=f"testlab.{key}",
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
                version="0.3.1",
                limits=Limits(max_output_bytes=2_000_000),
                documentation="Pure computation; methods, checks and limits in docs/testlab.md.",
            ),
            args,
            SensorOut,
            handler(f"testlab.{key}", fn, limit, NOTE),
            _scope,
            _sources,
            _health,
        )
        for key, name, description, args, fn, limit in _TOOLS
    ]
