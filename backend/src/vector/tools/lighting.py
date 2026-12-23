"""Lighting tools (``vector.lighting``; Directive #6 M8): LEDs, drivers, cooling, light guides,
diffusers, rooms and whole lamps. Pure computation (R0, ``light.model``). Methods, checks and
limits: docs/lighting.md."""

from __future__ import annotations

import math
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from vector.tools.base import Args, Tool, ToolContext, define
from vector.tools.models import Limits
from vector.tools.sensing import Model, Num, SensorOut, _f, _health, _sources, handler

CAP = "light.model"
NOTE = "Model, not a measurement."
Seed = Annotated[int, Field(ge=0, le=9999)]
Key = Annotated[str, Field(pattern=r"^[a-z0-9_]{2,24}$", description="key from light.led")]
Kind = Literal["any", "high_power", "mid_power", "cob", "indicator", "colour"]


def _led(key: str) -> Any:
    from vector.lighting.leds import BY_KEY

    if key not in BY_KEY:
        raise ValueError(f"no LED {key!r} in the library; there are: {', '.join(BY_KEY)}")
    return BY_KEY[key]


def _amp(led: Any, ma: float) -> float:
    if ma > led.max_a * 1000:
        raise ValueError(f"{led.name} takes at most {led.max_a * 1000:g} mA")
    return ma / 1000


# ---- LED choice


class LedArgs(Args):
    lumen: Num = _f(0.01, 1e6, 1000.0, "light the LEDs together must give")
    case_c: Num = _f(-40, 120, 60.0, "temperature at the solder point")
    cct: Num | None = _f(1800, 10000, None, "wanted colour temperature in kelvin")
    cri: int = Field(70, ge=0, le=100, description="lowest colour rendering index")
    kind: Kind = "any"
    current_share: Num = _f(0.02, 1, 0.5, "share of the highest current each LED runs at")


def _choose(a: LedArgs) -> tuple[dict[str, Any], str]:
    from vector.lighting import leds as L

    rows = L.choose(a.lumen, a.case_c, a.cct, a.cri, a.kind, a.current_share)
    for r in rows:
        r["colour"] = L.srgb_hex(r["cct"]) if r["cct"] else None
    good = [r for r in rows if r["fits"]]
    data: dict[str, Any] = {"leds": rows, "fitting": len(good), "to_check": True}
    if good:
        b = good[0]
        x = L.BY_KEY[b["key"]]
        curve = [i / 24 * x.max_a for i in range(1, 25)]
        pts = [L.settle(x, i, a.case_c) for i in curve]
        data["curve"] = {
            "ma": [1000 * i for i in curve],
            "lumen": [p.lumen for p, _ in pts],
            "lm_per_w": [p.lm_per_w for p, _ in pts],
            "junction_c": [t for _, t in pts],
        }
        text = (
            f"{len(good)} of {len(rows)} LEDs fit. Least power for {a.lumen:g} lm: {b['count']} × "
            f"{b['name']} ({b['maker']}) at {b['ma']:.0f} mA: {b['watt']:.1f} W, "
            f"{b['lm_per_w']:.0f} lm/W, junction {b['junction_c']:.0f} °C."
        )
    else:
        text = "No LED of the library fits all wishes; the table says what is missing."
    return data, text + " Typical values from memory: check the data sheets."


# ---- driver


class DriverArgs(Args):
    """A supply, a string of equal LEDs and the circuit between them."""

    kind: Literal["resistor", "linear", "buck", "boost"] = "buck"
    led: Key = "xpg3"
    series: int = Field(4, ge=1, le=60, description="LEDs in one string")
    parallel: int = Field(1, ge=1, le=100, description="strings side by side")
    led_ma: Num = _f(0.5, 5000, 700.0, "current of each LED")
    junction_c: Num = _f(-40, 150, 70.0)
    supply_v: Num = _f(1, 400, 24.0)
    supply_vary: Num = _f(0, 0.4, 0.1, "resistor: share the supply moves up and down")
    dropout_v: Num = _f(0, 5, 0.5, "linear")
    khz: Num = _f(20, 3000, 300.0, "switching frequency")
    ripple: Num = _f(0.05, 1, 0.3, "coil current peak to peak, share of its mean")
    switch_ohm: Num = _f(0, 10, 0.1)
    diode_v: Num = _f(0, 2, 0.5)
    coil_ohm: Num = _f(0, 20, 0.1)
    edge_ns: Num = _f(0, 500, 20.0, "time to switch on or off")
    out_uf: Num = _f(0, 1000, 4.7, "output capacitor")
    dim_hz: Num | None = _f(20, 100000, None, "frequency when dimmed by switching on and off")


def _driver(a: DriverArgs) -> tuple[dict[str, Any], str]:
    from vector.lighting import driver as D
    from vector.lighting import leds as L

    x = _led(a.led)
    p = L.at(x, _amp(x, a.led_ma), a.junction_c)
    amp = p.amp * a.parallel
    volt = p.volt * a.series
    above = L.at(x, p.amp * 1.01, a.junction_c)
    slope = (above.volt - p.volt) / (0.01 * p.amp) * a.series / a.parallel
    data: dict[str, Any] = {
        "kind": a.kind, "string_v": volt, "slope_ohm": slope, "leds": a.series * a.parallel,
    }  # fmt: skip
    share = 0.0
    hz = a.khz * 1000
    if a.kind == "resistor":
        r = D.resistor(a.supply_v, volt, slope, amp, a.supply_vary)
        if r["amp_high"] / a.parallel > x.max_a:
            data["warning"] = "above the highest current of the LED when the supply is high"
        text = (
            f"{r['ohm']:g} Ω: {1000 * r['amp']:.0f} mA, {r['resistor_w_high']:.2f} W in the "
            f"resistor at most; {1000 * r['amp_low']:.0f} to {1000 * r['amp_high']:.0f} mA when "
            f"the supply moves by ±{a.supply_vary:.0%}"
        )
    elif a.kind == "linear":
        r = D.linear(a.supply_v, volt, amp, a.dropout_v)
        text = f"{r['loss_w']:.2f} W of heat in the linear driver"
    else:
        r = D.switching(
            a.kind, a.supply_v, volt, slope, amp, a.khz, a.ripple, a.switch_ohm, a.diode_v,
            a.coil_ohm, a.edge_ns, a.out_uf,
        )  # fmt: skip
        if a.out_uf == 0 and a.kind == "boost":
            raise ValueError("a boost driver needs an output capacitor")
        w = D.waves(
            a.kind, r, a.supply_v, volt, slope, a.khz, a.switch_ohm, a.diode_v, a.coil_ohm,
            a.out_uf,
        )  # fmt: skip
        data["waves"] = w
        off = max(abs(w["mean_a"] / amp - 1), abs(w["coil_pp_a"] / r["inductor_pp_a"] - 1))
        data["checked_in_time"] = {"largest_difference": off, "agrees": off < 0.05}
        share = 100 * min(1.0, w["led_pp_a"] / 2 / amp)
        text = (
            f"{a.kind} at {a.khz:g} kHz: duty {r['duty']:.2f}, coil {r['inductor_uh']:.0f} µH for "
            f"{r['peak_a']:.2f} A peak, switch and diode for more than {r['switch_v']:.0f} V; "
            f"{r['loss_w']:.2f} W lost"
        )
        text += (
            "; the circuit simulated in time agrees"
            if off < 0.05
            else "; the circuit simulated in time differs: a larger output capacitor helps"
        )
    data |= r
    data["flicker"] = D.flicker(a.dim_hz, 100.0) if a.dim_hz else D.flicker(hz, share)
    text = (
        f"{a.series} in series × {a.parallel}: {volt:.1f} V, {1000 * amp:.0f} mA, "
        f"{volt * amp:.1f} W. {text}. Efficiency {r['efficiency']:.0%}. Flicker: "
        f"{data['flicker']['state']} (IEEE 1789)."
    )
    if "warning" in data:
        text += f" Careful: {data['warning']}."
    return data, text


# ---- cooling


class CoolArgs(Args):
    """LEDs on a board on a vertical plate-fin heat sink in still air."""

    led: Key = "xpg3"
    count: int = Field(6, ge=1, le=2000)
    led_ma: Num = _f(0.5, 5000, 700.0)
    ambient_c: Num = _f(-40, 80, 30.0)
    board_k_w: Num = _f(0, 200, 3.0, "K/W per LED from its solder point through the board")
    paste_k_w: Num = _f(0, 20, 0.1, "K/W between board and sink, all LEDs together")
    width_mm: Num = _f(5, 1000, 100.0)
    height_mm: Num = _f(5, 1000, 100.0, "along the fins, upright")
    base_mm: Num = _f(0.5, 50, 4.0)
    fin_mm: Num = _f(0, 200, 25.0, "0: a plain plate")
    fin_thick_mm: Num = _f(0.2, 20, 1.5)
    fins: int = Field(10, ge=0, le=300)
    conductivity: Num = _f(1, 2000, 200.0, "W/(m K); aluminium about 200")
    emissivity: Num = _f(0, 1, 0.85, "anodised or painted 0.85, bare 0.1")

    @model_validator(mode="after")
    def _room(self) -> CoolArgs:
        if self.fins == 1 and self.fin_mm > 0:
            raise ValueError("one fin is not modelled: give 0 or at least 2 fins")
        if self.fins > 1 and self.fins * self.fin_thick_mm >= self.width_mm - 0.5 * self.fins:
            raise ValueError("the fins leave less than 0.5 mm between them")
        return self


def _sink(a: Any) -> dict[str, Any]:
    return {
        "width": a.width_mm / 1000, "height": a.height_mm / 1000, "base": a.base_mm / 1000,
        "fin": a.fin_mm / 1000, "thick": a.fin_thick_mm / 1000, "count": a.fins,
        "k": a.conductivity, "emissivity": a.emissivity,
    }  # fmt: skip


def _cool(a: CoolArgs) -> tuple[dict[str, Any], str]:
    from vector.lighting import cooling as C

    x = _led(a.led)
    amp, sink = _amp(x, a.led_ma), _sink(a)
    r = C.chain(x, a.count, amp, a.ambient_c, a.board_k_w, a.paste_k_w, sink)
    p = r.pop("point")
    data: dict[str, Any] = {
        **r, "max_c": x.max_c, "lumen": a.count * p.lumen, "watt": a.count * p.watt,
        "lm_per_w": p.lm_per_w, "best_gap_mm": 1000 * C.best_gap(
            max(r["sink_c"] - a.ambient_c, 0.1), a.ambient_c, a.height_mm / 1000),
        "resistance": {"led": x.rth, "board": a.board_k_w, "paste": a.paste_k_w,
                       "sink": r["sink_k_per_w"]},
    }  # fmt: skip
    curve: dict[str, list[float]] = {"ma": [], "junction_c": [], "lumen": []}
    for i in range(1, 17):
        ma = 1000 * x.max_a * i / 16
        try:
            q = C.chain(x, a.count, ma / 1000, a.ambient_c, a.board_k_w, a.paste_k_w, sink)
        except ValueError:
            break
        curve["ma"].append(ma)
        curve["junction_c"].append(q["junction_c"])
        curve["lumen"].append(a.count * q["point"].lumen)
    data["curve"] = curve
    if a.fins > 1 and a.fin_mm > 0:
        sweep: dict[str, list[float]] = {"fins": [], "sink_c": []}
        top = min(300, int(a.width_mm / (a.fin_thick_mm + 2)))
        for n in sorted({max(2, round(2 + (top - 2) * i / 14)) for i in range(15)}):
            rise, _ = C.sink_rise(r["heat_w"], a.ambient_c, **{**sink, "count": n})
            sweep["fins"].append(n)
            sweep["sink_c"].append(a.ambient_c + rise)
        data["sweep"] = sweep
    ok = r["junction_c"] <= x.max_c
    text = (
        f"{a.count} × {x.name} at {a.led_ma:g} mA give {data['lumen']:.0f} lm from "
        f"{data['watt']:.1f} W, {r['heat_w']:.1f} W of it heat. Junction {r['junction_c']:.0f} °C "
        f"({'within' if ok else 'ABOVE'} the {x.max_c:g} °C limit), sink {r['sink_c']:.0f} °C, "
        f"{r['sink_k_per_w']:.2f} K/W."
    )
    if "sweep" in data:
        text += (
            f" Gap between fins {r['sink']['gap_mm']:.1f} mm; the most heat per volume needs about "
            f"{data['best_gap_mm']:.1f} mm."
        )
    if r["sink_c"] > 60:
        text += " The sink is too hot to touch for long."
    return data | {"within_limit": ok}, text


# ---- diffuser


class DiffuserArgs(Args):
    """A scattering sheet over a square grid of LEDs in a white box."""

    pitch_mm: Num = _f(2, 500, 30.0, "distance between LEDs")
    gap_mm: Num = _f(0.5, 500, 20.0, "LEDs to diffuser")
    led_lumen: Num = _f(0.01, 20000, 30.0)
    half_angle_deg: Num = _f(5, 80, 60.0, "half the beam angle of the LED")
    thick_mm: Num = _f(0.1, 20, 3.0)
    scatter_per_mm: Num = _f(0, 60, 6.0, "scattering events per mm; clear 0, opal sheet 3 to 15")
    forward: Num = _f(0, 0.98, 0.9, "mean cosine of the scattering angle; particles about 0.9")
    absorb_per_m: Num = _f(0, 200, 1.0, "absorption of the sheet, 1/m")
    index: Num = _f(1, 2.5, 1.49)
    box_reflectance: Num = _f(0, 0.99, 0.9)
    seed: Seed = 0

    @model_validator(mode="after")
    def _bound(self) -> DiffuserArgs:
        if self.thick_mm * self.scatter_per_mm > 120:
            raise ValueError("more than 120 scattering events across the sheet: use a thinner one")
        return self


def _diffuser(a: DiffuserArgs) -> tuple[dict[str, Any], str]:
    from vector.lighting import rays as R

    absorb = a.absorb_per_m / 1000
    total = a.scatter_per_mm + absorb
    if total <= 0:
        total = absorb = 1e-6
    tau, albedo = total * a.thick_mm, a.scatter_per_mm / total
    # light in a slab meets about 2 τ n² scatterers before it leaves: a fixed amount of work
    n = round(min(40_000, max(3_000, 4e6 / (2 * tau * a.index**2 + 1))))
    on = R.slab(tau, a.forward, albedo, a.index, False, n, a.seed)
    wide = R.slab(tau, a.forward, albedo, a.index, True, n, a.seed + 1)
    g = R.led_grid(a.pitch_mm, a.gap_mm, a.led_lumen, a.half_angle_deg, on, wide, a.box_reflectance)
    data = {
        "through": wide["passed"], "back": wide["back"], "kept": wide["kept"],
        "through_straight_on": on["passed"], "unscattered": on["straight"], "haze": on["haze"],
        "efficiency": g["efficiency"], "uniformity": g["uniformity"],
        "uniformity_bare": g["uniformity_bare"], "luminance": g["luminance"],
        "x_mm": g["x_mm"], "map": g["map"], "bare": g["bare"],
        "angles": {"deg": [math.degrees(math.acos(c)) for c in on["cos"]][::-1],
                   "per_sr": (on["per_sr"] / max(on["passed"], 1e-9))[::-1]},
        "rays": n,
    }  # fmt: skip
    text = (
        f"Of the light, {g['efficiency']:.0%} comes out (the sheet alone passes "
        f"{wide['passed']:.0%} and sends {wide['back']:.0%} back into the box); haze "
        f"{on['haze']:.0%}. Darkest to brightest place: {g['uniformity']:.0%}, against "
        f"{g['uniformity_bare']:.0%} on the sheet's back. Mean brightness "
        f"{g['luminance']:.0f} cd/m²."
    )
    if on["straight"] > 0.02 * on["passed"]:
        text += " Some light passes unscattered: the LEDs themselves stay visible."
    if g["uniformity"] < 0.8:
        text += " Spots stay visible: more distance, closer LEDs or a denser sheet."
    return data, text


# ---- light guides


class PlateArgs(Args):
    """A clear plate lit from an edge, with white dots underneath."""

    length_mm: Num = _f(5, 1000, 200.0, "away from the LEDs")
    width_mm: Num = _f(5, 1000, 100.0)
    thick_mm: Num = _f(0.3, 30, 3.0)
    index: Num = _f(1.2, 2.0, 1.49, "PMMA 1.49, polycarbonate 1.58")
    absorb_per_m: Num = _f(0, 50, 0.5)
    led_height_mm: Num = _f(0.1, 30, 2.0)
    both_sides: bool = False
    led_lumen: Num = _f(0.01, 1e5, 300.0, "all LEDs together")
    dots: Literal["graded", "even"] = "graded"
    dot_share: Num = _f(0.002, 0.85, 0.15, "even dots: share of the area")
    dot_reflectance: Num = _f(0.1, 1, 0.95)
    back_reflectance: Num = _f(0, 1, 0.95)
    edge_reflectance: Num = _f(0, 1, 0.9)
    seed: Seed = 0

    @model_validator(mode="after")
    def _flat(self) -> PlateArgs:
        if self.length_mm > 400 * self.thick_mm:
            raise ValueError("the plate is longer than 400 times its thickness")
        return self


def _plate(a: PlateArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.lighting import rays as R

    bins = 20
    k: dict[str, Any] = {
        "length": a.length_mm, "width": a.width_mm, "thick": a.thick_mm, "index": a.index,
        "per_m": a.absorb_per_m, "led_h": a.led_height_mm, "both": a.both_sides,
        "back_r": a.back_reflectance, "edge_r": a.edge_reflectance, "dot_r": a.dot_reflectance,
        "rays": 24_000, "seed": a.seed,
    }  # fmt: skip
    dots = np.full(bins, a.dot_share)
    plain = R.plate(**{**k, "dots": dots})
    got = plain
    seen: list[float] = []
    if a.dots == "graded":
        dots, seen = R.even_dots(8, bins, **k)
        got = R.plate(**{**k, "dots": dots, "seed": a.seed + 100})
    even = [float(p["along"].min() / p["along"].max()) for p in (got, plain)]
    area = a.length_mm * a.width_mm * 1e-6
    lum = a.led_lumen * got["out"] / area / math.pi
    data = {
        "out": got["out"], "lost": got["lost"], "uniformity": even[0],
        "uniformity_even_dots": even[1], "luminance": lum, "dots": dots, "along": got["along"],
        "along_even_dots": plain["along"], "map": got["map"] * lum, "rounds": seen,
        "x_mm": (np.arange(bins) + 0.5) * a.length_mm / bins, "rays": k["rays"],
        "balance": got["out"] + sum(got["lost"].values()) + got["left"],
    }  # fmt: skip
    worst = max(got["lost"], key=lambda n: got["lost"][n])
    names = {"entrance": "at the entrance", "material": "in the material", "dots": "in the dots",
             "edges": "at the edges", "back": "at the back sheet"}  # fmt: skip
    text = (
        f"{got['out']:.0%} of the light leaves at the top, {lum:.0f} cd/m² on average. Darkest to "
        f"brightest strip {even[0]:.0%}"
    )
    if a.dots == "graded":
        text += f" with graded dots ({dots.min():.0%} to {dots.max():.0%} of the area), "
        text += f"{even[1]:.0%} with even dots of {a.dot_share:.0%}"
    text += f". Most is lost {names[worst]} ({got['lost'][worst]:.0%})."
    return data, text


class PipeArgs(Args):
    """A flat light pipe with one bend, as thick as it is wide."""

    width_mm: Num = _f(0.2, 100, 3.0)
    before_mm: Num = _f(0.1, 1000, 20.0)
    radius_mm: Num = _f(0.05, 1000, 6.0, "inside radius of the bend")
    angle_deg: Num = _f(5, 180, 90.0)
    after_mm: Num = _f(0.1, 1000, 20.0)
    index: Num = _f(1.2, 2.0, 1.49)
    absorb_per_m: Num = _f(0, 50, 0.5)
    half_angle_deg: Num = _f(1, 89, 60.0, "cone the light enters in, outside the pipe")
    seed: Seed = 0

    @model_validator(mode="after")
    def _short(self) -> PipeArgs:
        if self.before_mm + self.after_mm > 500 * self.width_mm:
            raise ValueError("the pipe is longer than 500 times its width")
        return self


def _pipe(a: PipeArgs) -> tuple[dict[str, Any], str]:
    from vector.lighting import rays as R

    def run(radius: float, n: int) -> dict[str, Any]:
        return R.pipe(a.width_mm, a.before_mm, radius, a.angle_deg, a.after_mm, a.index,
                      a.absorb_per_m, a.half_angle_deg, n, a.seed)  # fmt: skip

    r = run(a.radius_mm, 30_000)
    radii = [a.width_mm * x for x in (0.1, 0.2, 0.4, 0.7, 1, 1.5, 2, 3, 4, 6, 8)]
    data = {
        **r, "width_mm": a.width_mm, "before_mm": a.before_mm, "after_mm": a.after_mm,
        "radius_mm": a.radius_mm, "angle_deg": a.angle_deg,
        "sweep": {"radius_mm": radii, "through": [run(x, 6000)["through"] for x in radii]},
        "rays": 30_000,
    }  # fmt: skip
    text = (
        f"{r['through']:.0%} of the light reaches the far end; {r['walls']:.0%} escapes, "
        f"{r['entrance']:.0%} is reflected at the entrance, {r['material']:.0%} absorbed. "
        f"Rays along the pipe stay inside from an inside radius of {r['safe_radius_mm']:.1f} mm."
    )
    return data, text


# ---- rooms


class RoomArgs(Args):
    """A room lit by equal lamps in the ceiling, with reflections."""

    length_m: Num = _f(0.5, 60, 6.0)
    width_m: Num = _f(0.5, 60, 4.0)
    height_m: Num = _f(1, 20, 2.8)
    plane_m: Num = _f(0, 10, 0.75, "height of the task")
    lamps_x: int = Field(3, ge=1, le=20)
    lamps_y: int = Field(2, ge=1, le=20)
    lamp_lumen: Num = _f(1, 2e5, 3000.0)
    lamp_watt: Num | None = _f(0.01, 5000, None, "power of one lamp, for W/m²")
    beam_deg: Num = _f(10, 160, 110.0, "full angle to half of the brightest candela")
    hang_m: Num = _f(0, 15, 0.0, "how far the lamps hang below the ceiling")
    ceiling: Num = _f(0, 0.9, 0.7)
    walls: Num = _f(0, 0.9, 0.5)
    floor: Num = _f(0, 0.9, 0.2)
    maintenance: Num = _f(0.3, 1, 0.8, "light left when old and dusty")
    use: Literal[
        "corridor", "stairs", "storage", "canteen", "reception", "classroom", "office",
        "workshop", "fine_assembly", "drawing",
    ] = "office"  # fmt: skip

    @model_validator(mode="after")
    def _order(self) -> RoomArgs:
        if self.height_m - self.hang_m <= self.plane_m + 0.1:
            raise ValueError("the lamps must hang above the task")
        if max(self.length_m, self.width_m) > 12 * min(self.length_m, self.width_m):
            raise ValueError("the room is longer than 12 times its width")
        return self


def _room(a: RoomArgs) -> tuple[dict[str, Any], str]:
    import numpy as np

    from vector.lighting import room as Q

    z = a.height_m - max(a.hang_m, 0.001)
    lamps = np.array([[x, y, z] for x in Q.grid(a.length_m, a.lamps_x)
                      for y in Q.grid(a.width_m, a.lamps_y)])  # fmt: skip
    r = Q.light(
        a.length_m, a.width_m, a.height_m, a.plane_m, lamps, a.lamp_lumen, Q.order(a.beam_deg / 2),
        (a.ceiling, a.walls, a.floor), a.maintenance,
    )  # fmt: skip
    need, even = Q.NEEDS[a.use]
    n, area = len(lamps), a.length_m * a.width_m
    ok = r["mean"] >= need and r["evenness"] >= even
    data = {
        **r, "lamps": lamps, "size_m": [a.length_m, a.width_m, a.height_m], "plane_m": a.plane_m,
        "needed_lux": need, "needed_evenness": even, "enough": ok,
        "lamps_for_need": math.ceil(n * need / r["mean"]),
        "ies": Q.ies(f"{a.lamp_lumen:g} lm lamp", a.lamp_lumen, a.lamp_watt or 0.0,
                     Q.order(a.beam_deg / 2), 0.2),
    }  # fmt: skip
    text = (
        f"{n} lamps of {a.lamp_lumen:g} lm: {r['mean']:.0f} lx on average at {a.plane_m:g} m, "
        f"evenness {r['evenness']:.2f}. "
        f"EN 12464-1 asks {need} lx and {even:g} for this use ({a.use.replace('_', ' ')}): "
        f"{'met' if ok else 'not met'}."
    )
    if r["mean"] < need:
        text += f" About {data['lamps_for_need']} such lamps would be needed."
    if a.lamp_watt is not None:
        data["watt_per_m2"] = n * a.lamp_watt / area
        data["watt_per_m2_100lx"] = data["watt_per_m2"] / r["mean"] * 100
        text += f" {data['watt_per_m2']:.1f} W/m²."
    if r["cell_m"]:
        text += f" The spots are narrow: values are averages over {r['cell_m']:.2g} m squares."
    text += (
        f" Taken: {a.lamps_x} × {a.lamps_y} lamps, room {a.height_m:g} m high, beam "
        f"{a.beam_deg:g}°, ceiling/walls/floor reflect {a.ceiling:.0%}/{a.walls:.0%}/{a.floor:.0%},"
        f" {a.maintenance:.0%} of the light left when old."
    )
    return data, text


# ---- whole lamp


class LampArgs(Args):
    """LEDs, driver, cooling and optics together: light, power, running time and cost of energy."""

    led: Key = "xpg3"
    count: int = Field(6, ge=1, le=2000)
    led_ma: Num = _f(0.5, 5000, 700.0)
    ambient_c: Num = _f(-40, 80, 25.0)
    sink_k_w: Num = _f(0, 200, 3.0, "K/W from the board to the air, from light.cooling")
    board_k_w: Num = _f(0, 200, 3.0, "K/W per LED through the board")
    optics_share: Num = _f(0.01, 1, 0.85, "share of the light that leaves lens and diffuser")
    driver_share: Num = _f(0.05, 1, 0.9, "efficiency of the driver, from light.driver")
    beam_deg: Num = _f(5, 160, 60.0, "full angle to half of the brightest candela")
    distance_m: Num = _f(0.05, 500, 2.0)
    battery_wh: Num | None = _f(0.01, 1e6, None)
    hours_per_day: Num = _f(0, 24, 4.0)


def _lamp(a: LampArgs) -> tuple[dict[str, Any], str]:
    from vector.lighting import leds as L
    from vector.lighting import room as Q

    x = _led(a.led)
    amp = _amp(x, a.led_ma)
    tj = a.ambient_c + 20.0
    p = L.at(x, amp, tj)
    for _ in range(200):
        p = L.at(x, amp, min(tj, 300))
        new = a.ambient_c + a.count * p.heat_w * a.sink_k_w + p.heat_w * (a.board_k_w + x.rth)
        if abs(new - tj) < 1e-6:
            break
        tj = 0.5 * (tj + new)
    if tj > 250:
        raise ValueError(f"the junction would reach {tj:.0f} °C: more cooling or less current")
    made, led_w = a.count * p.lumen, a.count * p.watt
    out, watt = made * a.optics_share, led_w / a.driver_share
    m = Q.order(a.beam_deg / 2)
    peak = out * (m + 1) / (2 * math.pi)
    light_w = out / L.ler(x)
    data: dict[str, Any] = {
        "lumen": out, "made_lumen": made, "watt": watt, "lm_per_w": out / watt, "led_watt": led_w,
        "junction_c": tj, "max_c": x.max_c, "within_limit": tj <= x.max_c, "candela": peak,
        "lux": peak / a.distance_m**2,
        "spot_m": 2 * a.distance_m * math.tan(math.radians(min(a.beam_deg, 170) / 2)),
        "beam_deg": a.beam_deg, "distance_m": a.distance_m, "cct": x.cct,
        "colour": L.colour_of(x),
        "kwh_per_year": watt * a.hours_per_day * 365 / 1000,
        "flow_w": {"driver": watt - led_w, "led_heat": a.count * p.heat_w,
                   "optics": made / L.ler(x) * (1 - a.optics_share), "light": light_w},
        "ies": Q.ies(f"{a.count} x {x.key}", out, watt, m, 0.05),
    }  # fmt: skip
    text = (
        f"{a.count} × {x.name} at {a.led_ma:g} mA: {out:.0f} lm from {watt:.1f} W "
        f"({out / watt:.0f} lm/W), junction {tj:.0f} °C "
        f"({'within' if data['within_limit'] else 'ABOVE'} {x.max_c:g} °C). {peak:.0f} cd in the "
        f"middle, {data['lux']:.0f} lx at {a.distance_m:g} m over about {data['spot_m']:.1f} m. "
        f"{data['kwh_per_year']:.1f} kWh a year at {a.hours_per_day:g} h a day."
    )
    if a.battery_wh:
        data["battery_hours"] = a.battery_wh / watt
        text += f" The battery lasts {data['battery_hours']:.1f} h."
    return data, text


_TOOLS: list[tuple[str, str, str, type[Args], Model, float]] = [
    ("led", "Choice of LEDs", "Which LEDs of a library give the wanted light, colour "
     "temperature and colour rendering, how many, at what power and junction temperature.",
     LedArgs, _choose, 15.0),
    ("driver", "LED driver", "Series resistor, linear, buck or boost driver for a string of LEDs: "
     "coil, stress, losses, efficiency, ripple simulated in time, flicker against IEEE 1789.",
     DriverArgs, _driver, 30.0),
    ("cooling", "LED cooling", "Junction, board and heat sink temperature of LEDs on a plate-fin "
     "heat sink in still air, light at that temperature, best fin gap.", CoolArgs, _cool, 30.0),
    ("diffuser", "Light diffuser", "Diffuser sheet over a grid of LEDs: light through, haze, "
     "brightness map and evenness, by Monte Carlo scattering.", DiffuserArgs, _diffuser, 45.0),
    ("plate", "Edge-lit light guide", "Clear plate lit from its edge with printed dots: traced "
     "efficiency, losses, brightness map, dot density that makes it even.",
     PlateArgs, _plate, 45.0),
    ("pipe", "Bent light pipe", "Light pipe with a bend: traced rays, light through against the "
     "bend radius.", PipeArgs, _pipe, 45.0),
    ("room", "Room lighting", "Lux map of a room with ceiling lamps and reflecting walls, "
     "evenness, EN 12464-1 need, power density, IES file.", RoomArgs, _room, 45.0),
    ("lamp", "Whole lamp", "LEDs, driver, cooling and optics together: lumens out, watts in, "
     "candela and lux at a distance, battery hours, energy per year, IES file.",
     LampArgs, _lamp, 15.0),
]  # fmt: skip

#: arguments of each tool, for the REST route
ARGS: dict[str, type[Args]] = {key: args for key, _, _, args, _, _ in _TOOLS}


def _scope(_a: Any, _ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [(CAP, None)]


def lighting_tools() -> list[Tool]:
    return [
        Tool(
            define(
                id=f"light.{key}",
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
                version={"room": "0.3.0", "diffuser": "0.1.0", "plate": "0.1.0"}.get(key, "0.2.0"),
                limits=Limits(max_output_bytes=2_000_000),
                documentation="Pure computation; methods, checks and limits in docs/lighting.md.",
            ),
            args,
            SensorOut,
            handler(f"light.{key}", fn, limit, NOTE),
            _scope,
            _sources,
            _health,
        )
        for key, name, description, args, fn, limit in _TOOLS
    ]
