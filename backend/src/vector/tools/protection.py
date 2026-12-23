"""Protective engineering tools (``vector.protection``; Directive #6 M5): cushions, impact on beams
and plates, crush tubes, laminates, insulation, spacing of live parts, seals, enclosures. Pure
computation (R0, ``protect.model``). Methods, checks and limits: docs/protection.md."""

from __future__ import annotations

import math
from itertools import pairwise
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from vector.tools.base import Args, Tool, ToolContext, define
from vector.tools.models import Limits
from vector.tools.sensing import Model, Num, SensorOut, _f, _health, _sources, handler

CAP = "protect.model"
NOTE = "Model, not a test: protection of people needs certified tests."
CHECK = "Material values are typical ones from memory: check the data sheets."
Key = Annotated[str, Field(pattern=r"^[a-z0-9_]{2,24}$")]
G = 9.80665


def _of(table: dict[str, Any], key: str, what: str) -> Any:
    if key not in table:
        raise ValueError(f"no {what} {key!r}; there are: {', '.join(table)}")
    return table[key]


def _list(x: Any) -> list[float]:
    return [float(f"{float(v):.5g}") for v in x]


def _say(v: float) -> str:
    """Three digits, 1,370 instead of 1.37e+03."""
    return f"{float(f'{v:.3g}'):,g}"


class Fall(Args):
    """How fast: give the drop height, or the speed at contact."""

    drop_m: Num | None = _f(0.001, 60, None, "height of a free fall")
    speed: Num | None = _f(0.01, 40, None, "speed at contact, m/s, instead of a height")

    def fast(self, height: float = 1.0) -> float:
        if self.speed is not None:
            return self.speed
        return math.sqrt(2 * G * (self.drop_m if self.drop_m is not None else height))


# ---- cushions


class CushionArgs(Fall):
    foam: Key = "epp60"
    mass_kg: Num = _f(0.001, 2000, 5.0)
    thick_mm: Num = _f(1, 1000, 30.0)
    area_cm2: Num = _f(0.1, 40000, 100.0, "area of the pad under the body")
    ball_mm: Num | None = _f(2, 2000, None, "radius of a round body; none: flat")
    limit_g: Num = _f(1, 2000, 100.0, "greatest deceleration the body stands")


def _cushion(a: CushionArgs) -> tuple[dict[str, Any], str]:
    from vector.kernel import budget
    from vector.protection import cushion as C

    foam, v = _of(C.BY_KEY, a.foam, "foam"), a.fast()
    area, ball = a.area_cm2 / 1e4, a.ball_mm / 1000 if a.ball_mm else None
    r = C.drop(foam, a.mass_kg, v, a.thick_mm / 1000, area, ball)
    most = max(0.6, 2 * a.thick_mm / 1000)
    rows = []
    for f in C.FOAMS:
        budget.check()
        d = C.drop(f, a.mass_kg, v, a.thick_mm / 1000, area, ball)
        t = C.least_thickness(f, a.mass_kg, v, area, ball, a.limit_g, most)
        rows.append({
            "key": f.key, "name": f.name, "peak_g": d["peak_g"], "bottomed": d["bottomed"],
            "strain": d["strain"], "least_mm": 1000 * t if t else None,
            "pad_kg": f.density * area * t if t else None,
        })  # fmt: skip
    rows.sort(key=lambda x: (x["least_mm"] is None, x["least_mm"] or x["peak_g"]))
    mine = next(x for x in rows if x["key"] == a.foam)
    sweep_t = [a.thick_mm * 1.22 ** (k - 7) for k in range(15)]
    sweep = [C.drop(foam, a.mass_kg, v, t / 1000, area, ball) for t in sweep_t]
    bad = r["bottomed"]
    data = {
        "speed": v, "energy_j": a.mass_kg * v**2 / 2, "peak_g": r["peak_g"],
        "crush_mm": 1000 * r["crush"], "strain": r["strain"], "bottomed": bad,
        "stop_ms": 1000 * r["stop_s"], "rebound": r["rebound"], "hic15": r["hic15"],
        "least_mm": mine["least_mm"], "within": not bad and r["peak_g"] <= a.limit_g,
        "pulse": {"ms": _list(1000 * r["t"]), "g": _list(r["g"]), "mm": _list(1000 * r["x"])},
        "stress": {"strain": _list(C._E[::25]), "mpa": _list(foam.stress(C._E[::25]))},
        "sweep": {"mm": _list(sweep_t), "g": [None if s["bottomed"] else float(s["peak_g"])
                                             for s in sweep]},
        "foams": rows, "name": foam.name,
    }  # fmt: skip
    text = (
        f"{a.mass_kg:g} kg at {v:.2f} m/s ({_say(data['energy_j'])} J) on {a.thick_mm:g} mm of "
        f"{foam.name}, {a.area_cm2:g} cm² under it: "
    )
    text += (
        "the pad is crushed through, so the blow is hard and the figures end there."
        if bad
        else f"{r['peak_g']:.0f} g at most, crushed by {100 * r['strain']:.0f}%, stopped in "
        f"{1000 * r['stop_s']:.1f} ms, rebound {r['rebound']:.1f} m/s."
    )
    text += (
        f" At least {mine['least_mm']:.0f} mm keep it under {a.limit_g:g} g."
        if mine["least_mm"]
        else f" No thickness of this foam on this area keeps it under {a.limit_g:g} g."
    )
    if foam.density * area * a.thick_mm / 1000 > a.mass_kg:
        text += (
            " The pad weighs more than the body: its own inertia, left out here, rules the blow."
        )
    return data, f"{text} {CHECK}"


# ---- a ball on a beam or a plate


class StrikeArgs(Fall):
    shape: Literal["plate", "beam"] = "plate"
    material: Key = "steel"
    length_mm: Num = _f(5, 5000, 200.0)
    width_mm: Num = _f(1, 5000, 200.0)
    thick_mm: Num = _f(0.1, 200, 8.0)
    ball: Key = "steel_hard"
    ball_mm: Num = _f(0.5, 300, 10.0, "radius of the ball")

    @model_validator(mode="after")
    def _thin(self) -> StrikeArgs:
        short = min(self.length_mm, self.width_mm if self.shape == "plate" else self.length_mm)
        if self.thick_mm > short / 5:
            raise ValueError("thicker than a fifth of its span: plate and beam theory do not hold")
        if self.shape == "plate" and max(self.length_mm, self.width_mm) > 10 * short:
            raise ValueError("a plate longer than ten widths: use a beam")
        return self


def _strike(a: StrikeArgs) -> tuple[dict[str, Any], str]:
    from vector.protection import strike as K

    m, b, v = _of(K.BY_KEY, a.material, "material"), _of(K.BY_KEY, a.ball, "material"), a.fast(0.05)
    size = (a.length_mm / 1000, a.width_mm / 1000, a.thick_mm / 1000)
    r = K.strike(m, b, a.ball_mm / 1000, v, a.shape, *size)
    k = K.static_stiffness(m, a.shape, *size)
    d = K.dent(m, a.shape, r["energy_j"], *size, v)
    # first yield under a ball at p0 = 1.6 yield (Johnson 1985)
    local = r["contact_mpa"] > 1.6 * m.yield_mpa
    strong = m.yield_mpa * d["factor"]
    bends = r["stress"] / 1e6 > strong
    data = {
        "speed": v, "energy_j": r["energy_j"], "force_n": r["force_n"],
        "contact_us": 1e6 * r["contact_s"], "deflection_mm": 1000 * r["deflection"],
        "stress_mpa": r["stress"] / 1e6, "yield_mpa": strong, "rate_factor": d["factor"],
        "contact_mpa": r["contact_mpa"], "dents": local, "bends": bends,
        "slow_force_n": r["slow_force_n"], "followed": r["followed"], "hits": r["hits"],
        "solid_force_n": r["solid_force_n"], "rebound": r["rebound"],
        "ball_kg": r["ball_kg"], "target_kg": r["target_kg"], "stiffness_n_mm": k / 1000,
        "left_mm": 1000 * d["deflection"] if bends else 0.0, "collapse_n": d["load_n"],
        "waves": {"us": _list(1e6 * x for x in r["t"]), "n": _list(r["f"]),
                  "um": _list(1e6 * x for x in r["w"]), "mpa": _list(x / 1e6 for x in r["s"])},
    }  # fmt: skip
    text = (
        f"Ball of {1000 * r['ball_kg']:.3g} g at {v:.2f} m/s: {_say(r['force_n'])} N for "
        f"{data['contact_us']:.0f} µs, the middle moves {data['deflection_mm']:.3g} mm, bending "
        f"{data['stress_mpa']:.0f} MPa against {strong:.0f} MPa yield at this speed. "
    )
    if r["hits"] > 1:
        text += f"It touches the part {r['hits']} times in that time"
        text += "; the force peaks of such chatter are only rough. " if r["hits"] > 5 else ". "
    if m.key == "glass":
        text += "Glass breaks from flaws: treat this as likely to break. " if bends or local else ""
    elif bends:
        text += (
            f"It yields: the elastic figures are too high, a lasting bend of about "
            f"{data['left_mm']:.2g} mm follows from the energy. "
        )
    elif local:
        text += "The part stays straight, with a small dent under the ball. "
    else:
        text += "It stays elastic. "
    if not r["followed"]:
        text += "The ball stays on the part for long: the figures are those of a slow load. "
    return data, text + CHECK


# ---- crush tubes


class CrushArgs(Fall):
    shape: Literal["round", "square"] = "round"
    material: Key = "steel"
    size_mm: Num = _f(5, 1000, 50.0, "mean diameter or side")
    wall_mm: Num = _f(0.1, 30, 1.5)
    length_mm: Num = _f(5, 3000, 200.0)
    mass_kg: Num = _f(0.01, 100000, 300.0)

    @model_validator(mode="after")
    def _ratio(self) -> CrushArgs:
        if not 10 <= self.size_mm / self.wall_mm <= 250:
            raise ValueError("size over wall must be 10 to 250 for these folding formulas")
        if self.length_mm < self.size_mm:
            raise ValueError("a tube shorter than its width does not fold regularly")
        return self


def _crush(a: CrushArgs) -> tuple[dict[str, Any], str]:
    from vector.protection import strike as K

    m, v = _of(K.BY_KEY, a.material, "material"), a.fast(1.5)
    if m.key in ("glass", "pc"):
        raise ValueError("these formulas hold for metals that fold, not for glass or plastic")
    if m.key in ("steel_hard", "ti64"):
        raise ValueError(f"{m.name} cracks instead of folding: use a soft steel or aluminium")
    size = (a.length_mm / 1000, a.mass_kg, v)
    r = K.crush(m, a.shape, a.size_mm / 1000, a.wall_mm / 1000, *size)
    walls = [a.wall_mm * 1.12 ** (k - 8) for k in range(17)]
    ok = [w for w in walls if 10 <= a.size_mm / w <= 250]
    rows = [K.crush(m, a.shape, a.size_mm / 1000, w / 1000, *size) for w in ok]
    bends = r["column_n"] < r["first_n"]
    data = {
        "speed": v, "energy_j": r["energy_j"], "mean_n": r["mean_n"], "first_n": r["first_n"],
        "crush_mm": 1000 * r["crush"], "most_mm": 1000 * r["most"], "enough": r["enough"],
        "holds_j": r["holds_j"], "tube_kg": r["tube_kg"], "per_kg_j": r["per_kg_j"],
        "g": r["g"], "stop_ms": 1000 * r["stop_s"], "left_speed": r["left_speed"],
        "mode": r["mode"], "bends": bends, "weight_n": r["weight_n"],
        "rate_factor": r["factor"], "column_n": r["column_n"],
        "sweep": {"mm": _list(ok), "crush_mm": _list(1000 * x["crush"] for x in rows),
                  "g": _list(x["g"] for x in rows), "enough": [x["enough"] for x in rows]},
    }  # fmt: skip
    text = (
        f"{a.mass_kg:g} kg at {v:.1f} m/s ({_say(r['energy_j'])} J): the tube folds in {r['mode']} "
        f"at {r['mean_n'] / 1000:.3g} kN on average"
    )
    text += (
        f", by {data['crush_mm']:.0f} of {data['most_mm']:.0f} mm; {r['g']:.0f} g on average. "
        if r["enough"]
        else f"; it is too short: used up, {r['left_speed']:.1f} m/s are left. "
    )
    if r["weight_n"] >= r["mean_n"]:
        text += (
            f"The weight alone, {r['weight_n'] / 1000:.3g} kN, is more than the tube holds: it "
            "never stops this mass. "
        )
    if m.key == "al6061":
        text += "This alloy in T6 often cracks instead of folding: annealed or 6063 is safer. "
    text += f"First peak up to {r['first_n'] / 1000:.3g} kN. "
    if bends:
        text += "It would rather bend sideways than fold: make it shorter or guide it. "
    return data, text + CHECK


# ---- laminates


class LaminateArgs(Args):
    ply: Key = "t300"
    angles: list[Annotated[float, Field(ge=-90, le=90)]] = Field(
        default=[0, 45, -45, 90, 90, -45, 45, 0], min_length=1, max_length=100,
        description="fibre angle of each ply in degrees, bottom to top",
    )  # fmt: skip
    ply_mm: Num | None = _f(0.02, 5, None, "ply thickness, instead of the usual one")
    nx: Num = _f(-1e5, 1e5, 100.0, "N per mm of edge")
    ny: Num = _f(-1e5, 1e5, 0.0)
    nxy: Num = _f(-1e5, 1e5, 0.0)
    mx: Num = _f(-1e6, 1e6, 0.0, "N·mm per mm of edge")
    my: Num = _f(-1e6, 1e6, 0.0)
    mxy: Num = _f(-1e6, 1e6, 0.0)
    cooled_k: Num = _f(0, 400, 0.0, "kelvin from curing to use, for the stresses left by curing")
    rule: Literal["tsai_wu", "max_stress", "hashin"] = "tsai_wu"


def _laminate(a: LaminateArgs) -> tuple[dict[str, Any], str]:
    from dataclasses import replace

    import numpy as np

    from vector.protection import laminate as L

    p = _of(L.BY_KEY, a.ply, "ply")
    if a.ply_mm:
        p = replace(p, thick=a.ply_mm)
    load = np.array([a.nx, a.ny, a.nxy, a.mx / 1000, a.my / 1000, a.mxy / 1000]) * 1000.0
    if not load.any():
        raise ValueError("give at least one force or moment")
    r = L.solve(p, a.angles, load, -a.cooled_k, a.rule)
    thick = p.thick * len(a.angles)
    e = L.engineering(r["k"], thick / 1000)
    steps = L.progressive(p, a.angles, load, -a.cooled_k, a.rule)
    first = steps[0]
    last = max(steps, key=lambda s: s["factor"])
    # stiffness of the whole plate turned by each angle
    spin = np.arange(0, 361, 5)
    ex = []
    for s in spin:
        k, _ = L.abd([L.stiffness(p)] * len(a.angles), [x - float(s) for x in a.angles], p.thick)
        ex.append(L.engineering(k * 1e0, thick)["ex"])
    flat = np.abs(r["k"][:3, 3:]).max() < 1e-6 * np.abs(r["k"][:3, :3]).max() * thick / 1000
    d = r["k"][3:, 3:]
    data = {
        "thick_mm": thick, "kg_m2": p.rho * thick / 1000, **{k: float(x) for k, x in e.items()},
        "ply": p.name, "balanced": bool(flat), "first_factor": first["factor"],
        "first_plies": first["plies"], "first_mode": first["mode"],
        "last_factor": last["factor"], "steps": steps, "holds": first["factor"] >= 1,
        "strain_ppm": _list(1e6 * r["strain"][:3]), "curve_1_m": _list(r["strain"][3:]),
        "a_n_mm": [_list(x / 1000) for x in r["k"][:3, :3]],
        "b_n": [_list(x) for x in r["k"][:3, 3:]], "d_n_mm": [_list(x * 1000) for x in d],
        "plies": [
            {"angle": x["angle"], "reserve": min(1e6, float(x["reserve"])), "mode": x["mode"],
             "low_mpa": _list(x["low"] / 1e6), "high_mpa": _list(x["high"] / 1e6)}
            for x in r["plies"]
        ],
        "polar": {"deg": _list(spin), "ex": _list(ex)},
    }  # fmt: skip
    text = (
        f"{len(a.angles)} plies of {p.name}, {thick:.3g} mm, {data['kg_m2']:.2f} kg/m²: "
        f"Ex {e['ex']:.1f}, Ey {e['ey']:.1f}, Gxy {e['gxy']:.1f} GPa. "
        f"First failure at {first['factor']:.2f} times this load ({first['mode']}, ply "
        f"{', '.join(map(str, first['plies'][:6]))}), the last at {last['factor']:.2f} times. "
    )
    if min(a.nx, a.ny) < 0 or a.nxy:
        text += "Buckling is not checked: a thin plate can buckle far below this load. "
    if not flat:
        text += "The stack is not symmetric: it warps under load and heat. "
    if not data["holds"]:
        text += "It does not hold this load. "
    return data, text + CHECK


# ---- insulation

Layer = tuple[Key, Annotated[float, Field(gt=0, le=2000)]]


class WallArgs(Args):
    layers: list[Layer] = Field(
        default=[("gypsum", 12.5), ("mineral_wool", 100), ("brick", 100)], min_length=1,
        max_length=12, description="material and mm, from the warm side to the cold side",
    )  # fmt: skip
    hot_c: Num = _f(-200, 1500, 20.0)
    cold_c: Num = _f(-200, 1500, -10.0)
    hot_h: Num = _f(0.5, 5000, 7.7, "W/(m² K) from the air to the warm face: 7.7 indoors")
    cold_h: Num = _f(0.5, 5000, 25.0, "W/(m² K) at the cold face: 25 outdoors")
    hot_humid: Num = _f(0, 1, 0.5, "relative humidity 0 to 1")
    cold_humid: Num = _f(0, 1, 0.8)
    area_m2: Num = _f(0.0001, 10000, 1.0)
    start_c: Num | None = _f(-200, 1500, None, "temperature before the warm side heats up")
    limit_c: Num | None = _f(-200, 1500, None, "temperature the cold face must not pass")
    minutes: Num = _f(0.01, 100000, 60.0)

    @model_validator(mode="after")
    def _way(self) -> WallArgs:
        if self.hot_c <= self.cold_c:
            raise ValueError("the first side must be the warmer one")
        if self.limit_c is not None and self.limit_c <= (
            self.start_c if self.start_c is not None else self.cold_c
        ):
            raise ValueError("the limit must be above the starting temperature")
        return self


def _wall(a: WallArgs) -> tuple[dict[str, Any], str]:
    from vector.protection import wall as W

    layers = [(k, t / 1000) for k, t in a.layers]
    for k, _ in layers:
        _of(W.LAYERS, k, "layer")
    s = W.steady(layers, a.hot_c, a.cold_c, a.hot_h, a.cold_h)
    over = [k for i, (k, _) in enumerate(layers) if s["faces"][i] > W.LAYERS[k][5]]
    data: dict[str, Any] = {
        "u": s["u"], "r": s["r"], "flux": s["flux"], "watt": s["flux"] * a.area_m2,
        "faces_c": _list(s["faces"]), "too_hot": over,
        "hot_c": a.hot_c, "cold_c": a.cold_c,
        "layers": [{"key": k, "name": W.LAYERS[k][0], "mm": 1000 * t, "r": r}
                   for (k, t), r in zip(layers, s["layer_r"], strict=True)],
    }  # fmt: skip
    text = (
        f"U {s['u']:.3g} W/(m² K), {data['watt']:.4g} W through {a.area_m2:g} m²; faces "
        f"{s['faces'][0]:.1f} and {s['faces'][-1]:.1f} °C. "
    )
    if a.hot_c <= 80 and a.cold_c >= -60:
        c = W.condense(layers, s["faces"], a.hot_c, a.cold_c, a.hot_humid, a.cold_humid)
        data |= {"dew_c": c["dew_c"], "wet": c["wet"], "vapour_pa": _list(c["vapour"]),
                 "saturated_pa": _list(c["saturated"]), "wet_inside": c["inside"],
                 "damp": {"at": _list(c["depth"]), "pa": _list(c["damp"]),
                          "full": _list(c["full"])}}  # fmt: skip
        if c["wet"]:
            text += "Water condenses " + (
                "on the warm face. "
                if c["wet"][0] == 0
                else f"at joint {c['wet'][0]} from the "
                "warm side: put a vapour barrier on the warm side. "
            )
        if c["inside"]:
            x = max(c["inside"], key=lambda i: i["ratio"])
            text += (
                f"Water condenses inside layer {x['layer'] + 1} from the warm side "
                f"({W.LAYERS[layers[x['layer']][0]][0]}), {100 * x['at']:.0f}% of the way through: "
                "put a vapour barrier on the warm side. "
            )
        if not c["wet"] and not c["inside"]:
            text += "No condensation. "
    if over:
        text += f"Too hot for: {', '.join(over)}. "
    if a.limit_c is not None:
        start = a.start_c if a.start_c is not None else a.cold_c
        w = W.warm_up(
            layers,
            start,
            a.hot_c,
            a.cold_c,
            a.hot_h,
            a.cold_h,
            60 * a.minutes,
            a.limit_c,
            [(p + q) / 2 for p, q in pairwise(s["faces"])],
        )
        data["heat"] = {
            "minutes": _list(w["t"] / 60), "face_c": _list(w["face"]), "limit_c": a.limit_c,
            "reached_min": w["when"] / 60 if w["when"] else None, "final_c": w["final"],
            "x_mm": _list(1000 * w["x"]), "at_min": _list(w["shots"] / 60),
            "fields_c": [_list(f) for f in w["fields"]],
        }  # fmt: skip
        text += (
            f"Starting at {start:g} °C, the cold face reaches {a.limit_c:g} °C after "
            f"{w['when'] / 60:.3g} minutes. "
            if w["when"]
            else f"The cold face never reaches {a.limit_c:g} °C (at most {w['final']:.0f} °C). "
        )
    return data, text + CHECK


class BlanketArgs(Args):
    hot_c: Num = _f(-270, 1000, 20.0)
    cold_c: Num = _f(-272, 1000, -196.0)
    shields: int = Field(10, ge=0, le=100, description="foils between the two walls")
    foil_e: Num = _f(0.005, 1, 0.03, "emissivity of the foils")
    wall_e: Num = _f(0.005, 1, 0.2, "emissivity of the two walls")
    contact: Num = _f(0, 100, 0.05, "W/(m² K) through spacers in each gap; 0: none touches")
    pressure_pa: Num = _f(0, 1, 0.001, "pressure of the gas left, below 1 Pa")

    @model_validator(mode="after")
    def _way(self) -> BlanketArgs:
        if self.hot_c <= self.cold_c:
            raise ValueError("the first wall must be the warmer one")
        return self


def _blanket(a: BlanketArgs) -> tuple[dict[str, Any], str]:
    from vector.kernel import budget
    from vector.protection import wall as W

    def at(n: int, p: float = a.pressure_pa) -> dict[str, float]:
        budget.check()
        return W.blanket(a.hot_c, a.cold_c, n, a.foil_e, a.wall_e, a.contact, p)

    r = at(a.shields)
    counts = sorted({0, 1, 2, 3, 5, 7, 10, 15, 20, 30, a.shields})
    press = [10 ** (-5 + k / 2) for k in range(11)]
    data = {
        **r, "bare": at(0)["flux"], "shields": a.shields,
        "sweep": {"shields": _list(counts), "flux": _list(at(n)["flux"] for n in counts)},
        "gas": {"log_pa": _list(math.log10(p) for p in press),
                "flux": _list(at(a.shields, p)["flux"] for p in press)},
    }  # fmt: skip
    return data, (
        f"{a.shields} foils in vacuum: {r['flux']:.3g} W/m² instead of {data['bare']:.3g} W/m² "
        f"without foils. Seams, screws and pressed layers make real blankets 2 to 5 times worse."
    )


# ---- live parts


class SpacingArgs(Args):
    working_v: Num = _f(1, 1000, 230.0, "voltage across the insulation, V rms")
    mains_v: Num | None = _f(1, 1000, None, "line to neutral of the supply; none: as above")
    category: int = Field(2, ge=1, le=4, description="overvoltage category I to IV")
    degree: int = Field(2, ge=1, le=3, description="pollution degree")
    material: Key = "fr4"
    cti: Num | None = _f(100, 1000, None, "comparative tracking index, instead of the material's")
    altitude_m: Num = _f(0, 20000, 0.0)
    reinforced: bool = False
    sheet_mm: Num = _f(0.01, 50, 0.4, "thickness of solid insulation")


def _spacing(a: SpacingArgs) -> tuple[dict[str, Any], str]:
    from vector.protection import spacing as P

    name, _, _, own = _of(P.SOLIDS, a.material, "insulation")
    cti = a.cti or own
    r = P.spacing(a.working_v, a.mains_v, a.category, a.degree, cti, a.altitude_m, a.reinforced)
    kv = P.solid(a.material, a.sheet_mm)
    gaps = [0.005 * 1.3**k for k in range(32)]
    data = {
        **r, "cti": cti, "name": name, "sheet_kv": kv,
        "sheet_reserve": 1000 * kv / r["designed_impulse_v"],
        "clear_breakdown_v": P.paschen(r["clearance_mm"], _bar(a.altitude_m)),
        "curve": P.curves(a.degree, cti, a.reinforced),
        "air": {"mm": _list(gaps), "kv": _list(P.paschen(g, _bar(a.altitude_m)) / 1000
                                               for g in gaps)},
    }  # fmt: skip
    kind = "Reinforced" if a.reinforced else "Basic"
    weak = (
        "A tracking index below 175 is not recommended above 630 V in pollution degree 3. "
        if cti < 175 and a.degree == 3 and a.working_v > 630
        else ""
    )
    data["weak"] = bool(weak)
    return data, (
        f"{kind} insulation for {a.working_v:g} V: at least {r['clearance_mm']:.2f} mm through air "
        f"and {r['creepage_mm']:.2f} mm along the surface ({name}, group "
        f"{'I' * r['group']}, pollution degree {a.degree}, "
        f"overvoltage category {('I', 'II', 'III', 'IV')[a.category - 1]}, "
        f"{r['designed_impulse_v']:.0f} V impulse). {a.sheet_mm:g} mm of {name} breaks down near "
        f"{kv:.3g} kV in a short test. {weak}Tables of IEC 60664-1 typed from memory: compare with "
        "the current edition; product standards can ask for more."
    )


def _bar(altitude: float) -> float:
    return float(1.01325 * max(0.05, 1 - 2.25577e-5 * altitude) ** 5.25588)


# ---- seals and enclosures


class SealArgs(Args):
    kind: Literal["piston", "rod", "face"] = "piston"
    bore_mm: Num = _f(2, 3000, 50.0, "bore the piston runs in, rod, or outside of a face groove")
    cord_mm: Num = _f(0.5, 20, 3.53)
    inner_mm: Num | None = _f(0.5, 3000, None, "inner diameter of the ring; none: a fitting one")
    depth_mm: Num | None = _f(0.2, 20, None, "groove depth; none: the usual one")
    width_mm: Num | None = _f(0.3, 40, None, "groove width; none: the usual one")
    gap_mm: Num = _f(0, 2, 0.05, "slit on one side; a face groove has none")
    rubber: Key = "nbr"
    shore: Num | None = _f(40, 95, None, "hardness Shore A")
    bar: Num = _f(0, 1000, 10.0)
    low_c: Num = _f(-100, 300, -10.0)
    high_c: Num = _f(-100, 300, 60.0)

    @model_validator(mode="after")
    def _fits(self) -> SealArgs:
        if self.low_c > self.high_c:
            raise ValueError("low_c must be below high_c")
        if self.kind != "rod" and self.bore_mm < 3 * self.cord_mm:
            raise ValueError("the bore is too small for this cord")
        return self


def _seal(a: SealArgs) -> tuple[dict[str, Any], str]:
    from vector.protection import seal as E

    rubber = _of(E.RUBBERS, a.rubber, "rubber")
    shore = a.shore or rubber[1]
    gap = 0.0 if a.kind == "face" else a.gap_mm  # the faces touch
    depth, width = E.groove(a.kind, a.cord_mm, gap)
    depth, width = a.depth_mm or depth, a.width_mm or width
    if width < 0.8 * a.cord_mm or depth > 1.5 * a.cord_mm:
        raise ValueError("the groove does not fit this cord")
    seat = {"piston": a.bore_mm - 2 * (depth + gap), "rod": a.bore_mm,
            "face": a.bore_mm - 2 * a.cord_mm}[a.kind]  # fmt: skip
    if seat <= 0:
        raise ValueError("the groove is deeper than the part")
    inner = a.inner_mm or round(seat / (1.0 if a.kind != "piston" else 1.02), 2)
    r = E.ring(a.kind, a.bore_mm, a.cord_mm, inner, depth, width, gap, a.rubber, shore,
               a.bar, a.low_c, a.high_c)  # fmt: skip
    bad = E.judge(a.kind, r, a.rubber, gap, a.low_c, a.high_c)
    data = {
        **{k: x for k, x in r.items() if k not in ("cold", "room", "hot")},
        "states": {k: r[k] for k in ("cold", "room", "hot")}, "wrong": bad, "good": not bad,
        "squeeze": r["room"]["squeeze"], "fill": r["room"]["fill"], "inner_mm": inner,
        "depth_mm": depth, "width_mm": width, "gap_mm": gap, "shore": shore, "name": rubber[0],
    }  # fmt: skip
    say = {
        "squeeze_low": "too little squeeze", "squeeze_high": "too much squeeze",
        "fill_high": "the groove is too full", "stretch_high": "the ring is stretched too far",
        "ring_loose": "the ring is too large", "gap_wide": "the slit is too wide for this "
        "pressure: harder rubber or a back-up ring", "too_cold": "too cold for this rubber",
        "too_hot": "too hot for this rubber",
    }  # fmt: skip
    return data, (
        f"O-ring {inner:g} × {a.cord_mm:g} mm, {rubber[0]} {shore:g} Shore A, groove {depth:g} × "
        f"{width:g} mm: squeeze {100 * data['squeeze']:.0f}%, fill {100 * data['fill']:.0f}%, "
        f"stretch {100 * r['stretch']:.1f}%, squeezed with {_say(r['force_n'])} N around the ring. "
        + (f"Slit {gap:g} mm on one side. " if gap else "")
        + (
            "Fits the usual limits. "
            if not bad
            else f"Not right: {'; '.join(say[b] for b in bad)}. "
        )
        + CHECK
    )


class EnclosureArgs(Args):
    solid: Literal["0", "1", "2", "3", "4", "5", "6", "X"] = "6"
    water: Literal["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "X"] = "7"
    code_only: bool = Field(False, description="only the meaning of the code, no screws")
    depth_m: Num = _f(0.05, 100, 1.0, "depth under water, for 7 and 8")
    length_mm: Num = _f(10, 3000, 160.0, "inside of the seal")
    width_mm: Num = _f(10, 3000, 100.0)
    seal_n_mm: Num = _f(0.05, 100, 2.0, "load the seal needs, N per mm")
    pitch_mm: Num = _f(5, 500, 60.0, "distance between screws")
    cover_mm: Num = _f(0.5, 50, 4.0)
    cover_gpa: Num = _f(0.5, 250, 69.0, "stiffness of the cover: aluminium 69, plastic 2.3")
    flange_mm: Num = _f(3, 200, 12.0, "width of the rim the screws press on")


def _enclosure(a: EnclosureArgs) -> tuple[dict[str, Any], str]:
    from vector.protection import seal as E

    code = E.ip(a.solid, a.water, a.depth_m)
    end = "The code is earned by the test of IEC 60529, not by calculation."
    notes = "".join(f"Note: {n}. " for n in code["notes"])
    head = f"IP{a.solid}{a.water}: solids: {code['solid']}; water: {code['water']}. "
    if a.code_only:
        return {"code": f"IP{a.solid}{a.water}", **code}, head + notes + end
    # water outside presses the cover onto the box: the screws only load the seal
    b = E.bolts(2 * (a.length_mm + a.width_mm), a.seal_n_mm, 0.0, a.length_mm * a.width_mm,
                a.pitch_mm, a.cover_mm, a.cover_gpa, a.flange_mm)  # fmt: skip
    bow, stress = E.pressed(code["bar"], a.length_mm, a.width_mm, a.cover_mm, a.cover_gpa)
    pitches = [a.pitch_mm * f for f in (0.4, 0.6, 0.8, 1.0, 1.25, 1.5, 2.0, 2.5)]
    rows = [E.bolts(2 * (a.length_mm + a.width_mm), a.seal_n_mm, 0.0,
                    a.length_mm * a.width_mm, p, a.cover_mm, a.cover_gpa, a.flange_mm)
            for p in pitches]  # fmt: skip
    data = {
        "code": f"IP{a.solid}{a.water}", **code, **b, "press_mm": bow, "press_mpa": stress,
        "tight": b["bow_mm"] <= 0.1,
        "sweep": {"mm": _list(x["pitch_mm"] for x in rows),
                  "bow": _list(x["bow_mm"] for x in rows)},
    }  # fmt: skip
    text = (
        f"{head}{b['count']:g} screws, "
        f"{_say(b['each_n'])} N each; the cover bows {b['bow_mm']:.2g} mm between them"
    )
    text += (
        ". " if data["tight"] else ": too much for a seal, put them closer or use a thicker cover. "
    )
    if bow:
        text += (
            f"The water presses the cover {bow:.2g} mm inwards in the middle, {stress:.3g} MPa "
            "in the cover: compare with the strength of its material. "
        )
        if bow > a.cover_mm:
            text += "That is more than its thickness: use a thicker cover or ribs. "
    return data, text + notes + end


class GasketArgs(Args):
    material: Key = "fibre"
    inner_mm: Num = _f(5, 5000, 100.0)
    outer_mm: Num = _f(8, 5200, 130.0, "outside of the gasket, within the screws")
    bar: Num = _f(0, 400, 10.0, "pressure inside")
    temp_c: Num = _f(-200, 800, 20.0)
    screws: int = Field(8, ge=3, le=120)
    allowed_mpa: Num = _f(20, 800, 170.0, "stress allowed in the screws in use: class 8.8 about "
                          "170 under this rule")  # fmt: skip

    @model_validator(mode="after")
    def _ring(self) -> GasketArgs:
        if self.outer_mm < self.inner_mm + 4:
            raise ValueError("the gasket must be at least 2 mm wide")
        return self


def _gasket(a: GasketArgs) -> tuple[dict[str, Any], str]:
    from vector.protection import seal as E

    name, m, y, least, most, crush = _of(E.GASKETS, a.material, "gasket")
    r = E.gasket(a.material, a.inner_mm, a.outer_mm, a.bar, a.screws, a.allowed_mpa)
    bars = [max(a.bar, 1.0) * f / 8 for f in range(21)]
    rows = [E.gasket(a.material, a.inner_mm, a.outer_mm, p, a.screws, a.allowed_mpa) for p in bars]
    hot, cold = a.temp_c > most, a.temp_c < least
    crushed = r["gasket_mpa"] > crush
    around = math.pi * (a.outer_mm + 2 * (r["thread"] or 64)) / a.screws
    wide = around > 8 * (r["thread"] or 64)
    tight = around < 2.5 * (r["thread"] or 64)
    data = {
        **r, "name": name, "m": m, "y_mpa": y, "too_hot": hot, "pitch_mm": around, "wide": wide,
        "too_cold": cold, "crushed": crushed, "crush_mpa": crush,
        "no_room": tight,
        "sweep": {"bar": _list(bars), "need_n": _list(x["need_n"] for x in rows),
                  "seat_n": _list(x["seat_n"] for x in rows)},
    }  # fmt: skip
    text = (
        f"Ring gasket of {name}, {a.inner_mm:g} to {a.outer_mm:g} mm: {_say(r['seat_n'])} N to "
        f"seat it, {_say(r['lift_n'] + r['grip_n'])} N to keep it tight at {a.bar:g} bar. "
        f"{a.screws} screws carry {_say(r['each_n'])} N each: "
    )
    text += (
        f"M{r['thread']} at up to {a.allowed_mpa:g} MPa. "
        if r["thread"]
        else "more than M64 can hold, use more screws. "
    )
    if wide:
        text += "The screws stand far apart: the flange can bow between them, use more. "
    if hot:
        text += f"Too hot for this gasket (up to {most} °C). "
    if cold:
        text += f"Too cold for this gasket (from {least} °C). "
    if crushed:
        text += (
            f"{_say(r['gasket_mpa'])} MPa crushes it (about {crush} MPa): take a stronger or wider "
            "gasket. "
        )
    if tight and not crushed:
        text += (
            "The screws do not fit side by side with room for a spanner: use fewer, larger ones. "
        )
    if y == 0:
        text += "Soft rubber needs little to seal, but squeeze it by 15 to 30%. "
    return data, text + (
        "Factors m and y of ASME VIII typed from memory: check them. A pressure vessel needs the "
        "full rules and an inspector."
    )


_TOOLS: list[tuple[str, str, str, type[Args], Model, float]] = [
    ("cushion", "Impact cushion", "Mass dropped on foam: deceleration, crush, rebound, HIC, least "
     "thickness, comparison of foams.", CushionArgs, _cushion, 45.0),
    ("strike", "Ball on plate or beam", "Impact of a ball on a supported plate or beam: contact "
     "force in time, deflection, stress, dent, lasting bend.", StrikeArgs, _strike, 45.0),
    ("crush", "Crush tube", "Metal tube crushed end-on as an energy absorber: mean force, first "
     "peak, crush length, energy per kilogram.", CrushArgs, _crush, 15.0),
    ("laminate", "Laminate", "Classical laminate theory: ABD, stiffness, ply stresses, first and "
     "last ply failure by Tsai-Wu, greatest stress or Hashin.", LaminateArgs, _laminate, 30.0),
    ("wall", "Layered insulation", "Heat through layers, face temperatures, condensation, and the "
     "time until the cold side gets too warm.", WallArgs, _wall, 15.0),
    ("blanket", "Foil insulation in vacuum", "Multilayer insulation: heat through foils by "
     "radiation, spacers and gas left.", BlanketArgs, _blanket, 15.0),
    ("spacing", "Spacing of live parts", "Clearance and creepage after IEC 60664-1, strength of "
     "air gaps and solid insulation.", SpacingArgs, _spacing, 15.0),
    ("seal", "O-ring", "O-ring in a piston, rod or face groove: squeeze, fill, stretch, force, "
     "allowed slit, cold and hot.", SealArgs, _seal, 15.0),
    ("enclosure", "Enclosure and IP code", "Meaning of an IP code (IEC 60529), screw number and "
     "load for a sealed cover, bow between screws.", EnclosureArgs, _enclosure, 15.0),
    ("gasket", "Flange gasket", "Ring gasket between flanges after ASME VIII: load to seat it, "
     "load to keep it tight under pressure, screws.", GasketArgs, _gasket, 15.0),
]  # fmt: skip

#: arguments of each tool, for the REST route
ARGS: dict[str, type[Args]] = {key: args for key, _, _, args, _, _ in _TOOLS}


def _scope(_a: Any, _ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [(CAP, None)]


def protection_tools() -> list[Tool]:
    return [
        Tool(
            define(
                id=f"protect.{key}",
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
                version={"gasket": "0.2.0", "strike": "0.5.0"}.get(key, "0.3.0"),
                limits=Limits(max_output_bytes=2_000_000),
                documentation="Pure computation; methods, checks and limits in docs/protection.md.",
            ),
            args,
            SensorOut,
            handler(f"protect.{key}", fn, limit, NOTE),
            _scope,
            _sources,
            _health,
        )
        for key, name, description, args, fn, limit in _TOOLS
    ]
