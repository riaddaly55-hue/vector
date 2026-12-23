/** Inputs, headline values and charts of each view of the light lab. */
import type { Series } from "../flight/LineChart";
import type { MessageKey } from "../i18n/messages";
import { at, f, fill, type Field, type Head, type Plot } from "../lab/form";
import { list, pick, type Data } from "../sensors/spec";

export const MODES = ["lamp", "led", "driver", "cooling", "diffuser", "plate", "pipe", "room"] as const;
export type Mode = (typeof MODES)[number];
/** Keys of the LED library (backend ``vector.lighting.leds``). */
export const LEDS = ["xpg3", "xpe2", "xhp50", "oslon80", "nichia219", "lm301b", "lm561c", "nichia757", "generic2835", "generic5730", "cxb1512", "vero10", "cob3838", "white5mm", "white0603", "xpg3_27", "xpg3_65", "nichia219_27", "lm301b_27", "lm301b_65", "red_xpe", "amber_xpe"];
const led = () => f("led", "xpg3", { options: LEDS });

export const SPEC: Record<Mode, Field[]> = {
  lamp: [led(), f("count", "6"), f("led_ma", "700"), f("beam_deg", "60"), f("distance_m", "2"), f("optics_share", "0.85"), f("driver_share", "0.9"), f("sink_k_w", "3"), f("board_k_w", "3"), f("ambient_c", "25"), f("battery_wh", "50"), f("hours_per_day", "4")],
  led: [f("kind", "any", { options: ["any", "high_power", "mid_power", "cob", "indicator", "colour"] }), f("lumen", "1000"), ...at(["any", "high_power", "mid_power", "cob", "indicator"], f("cct", "4000"), f("cri", "80")), f("current_share", "0.5"), f("case_c", "60")],
  driver: [f("kind", "buck", { options: ["buck", "boost", "linear", "resistor"] }), led(), f("series", "4"), f("parallel", "1"), f("led_ma", "700"), f("junction_c", "70"), f("supply_v", "24"),
    ...at(["resistor"], f("supply_vary", "0.1")), ...at(["linear"], f("dropout_v", "0.5")),
    ...at(["buck", "boost"], f("khz", "300"), f("ripple", "0.3"), f("out_uf", "4.7"), f("switch_ohm", "0.1"), f("diode_v", "0.5"), f("coil_ohm", "0.1"), f("edge_ns", "20")), f("dim_hz", "")],
  cooling: [led(), f("count", "6"), f("led_ma", "700"), f("ambient_c", "30"), f("width_mm", "100"), f("height_mm", "100"), f("fins", "10"), f("fin_mm", "25"), f("fin_thick_mm", "1.5"), f("base_mm", "4"), f("board_k_w", "3"), f("paste_k_w", "0.1"), f("conductivity", "200"), f("emissivity", "0.85")],
  diffuser: [f("pitch_mm", "30"), f("gap_mm", "20"), f("led_lumen", "30"), f("half_angle_deg", "60"), f("thick_mm", "3"), f("scatter_per_mm", "6"), f("forward", "0.9"), f("absorb_per_m", "1"), f("index", "1.49"), f("box_reflectance", "0.9"), f("seed", "0")],
  plate: [f("dots", "graded", { options: ["graded", "even"] }), f("dot_share", "0.15"), f("length_mm", "200"), f("width_mm", "100"), f("thick_mm", "3"), f("led_height_mm", "2"), f("led_lumen", "300"), f("both_sides", "0", { check: true }), f("index", "1.49"), f("absorb_per_m", "0.5"), f("dot_reflectance", "0.95"), f("back_reflectance", "0.95"), f("edge_reflectance", "0.9"), f("seed", "0")],
  pipe: [f("width_mm", "3"), f("radius_mm", "6"), f("angle_deg", "90"), f("before_mm", "20"), f("after_mm", "20"), f("half_angle_deg", "60"), f("index", "1.49"), f("absorb_per_m", "0.5"), f("seed", "0")],
  room: [f("use", "office", { options: ["office", "classroom", "workshop", "corridor", "stairs", "storage", "canteen", "reception", "fine_assembly", "drawing"] }), f("length_m", "6"), f("width_m", "4"), f("height_m", "2.8"), f("plane_m", "0.75"), f("lamps_x", "3"), f("lamps_y", "2"), f("lamp_lumen", "3000"), f("lamp_watt", "25"), f("beam_deg", "110"), f("hang_m", "0"), f("ceiling", "0.7"), f("walls", "0.5"), f("floor", "0.2"), f("maintenance", "0.8")],
};
export const plain = (x: Field) => x.key === "led";
export const bodyOf = (m: Mode, value: (f: Field) => string) => fill(SPEC[m], value);
export const START = { driver: {
  resistor: { led: "white5mm", series: "3", led_ma: "20", supply_v: "12" },
  linear: { led: "xpg3", series: "4", led_ma: "350", supply_v: "12" },
  buck: { led: "xpg3", series: "4", led_ma: "700", supply_v: "24" },
  boost: { led: "xpg3", series: "12", led_ma: "350", supply_v: "12" },
} };

const low = (limit: number) => (v: number) => v < limit;
export const HEADS: Record<Mode, Head[]> = {
  lamp: [["lumen", "lm"], ["watt", "W"], ["lm_per_w", "lm/W"], ["lux", "lx"], ["candela", "cd"], ["spot_m", "m"], ["junction_c", "°C"], ["battery_hours", "h"], ["kwh_per_year", "kWh"]],
  led: [["fitting", "", low(1)]],
  driver: [["string_v", "V"], ["efficiency", "%", low(0.6)], ["loss_w", "W"], ["ohm", "Ω"], ["duty", ""], ["inductor_uh", "µH"], ["peak_a", "A"], ["switch_v", "V"], ["flicker.percent", "%"], ["waves.mean_a", "A"]],
  cooling: [["junction_c", "°C"], ["sink_c", "°C", (v) => v > 60], ["lumen", "lm"], ["watt", "W"], ["heat_w", "W"], ["sink_k_per_w", "K/W"], ["sink.gap_mm", "mm"], ["best_gap_mm", "mm"]],
  diffuser: [["efficiency", "%"], ["uniformity", "%", low(0.8)], ["uniformity_bare", "%"], ["through", "%"], ["haze", "%"], ["luminance", "cd/m²"]],
  plate: [["out", "%"], ["uniformity", "%", low(0.7)], ["uniformity_even_dots", "%"], ["luminance", "cd/m²"], ["lost.edges", "%"], ["lost.material", "%"]],
  pipe: [["through", "%", low(0.6)], ["walls", "%"], ["entrance", "%"], ["safe_radius_mm", "mm"]],
  room: [["mean", "lx"], ["evenness", ""], ["min", "lx"], ["max", "lx"], ["watt_per_m2", "W/m²"], ["watt_per_m2_100lx", "W/m²"], ["lamps_for_need", ""]],
};
export const SHARE = /^(efficiency|uniformity|uniformity_bare|uniformity_even_dots|through|haze|out|walls|entrance|lost\..*)$/;

export function plots(m: Mode, d: Data, name: (k: MessageKey) => string): Plot[] {
  const one = (label: MessageKey, x: string, y: string, dashed = false, k = 1): Series => ({ name: name(label), x: list(d, x), y: list(d, y).map((v) => v * k), dashed });
  if (m === "led" && d.curve) return [
    { id: "lumen", title: "li.c.lumen", unit: "lm", x: "mA", series: [one("li.c.lumen", "curve.ma", "curve.lumen")] },
    { id: "eff", title: "li.c.eff", unit: "lm/W", x: "mA", series: [one("li.c.eff", "curve.ma", "curve.lm_per_w")] }];
  if (m === "driver" && d.waves) return [
    { id: "coil", title: "li.c.current", unit: "A", x: "µs", series: [one("li.c.coil", "waves.us", "waves.coil_a"), one("li.c.led", "waves.us", "waves.led_a", true)] }];
  if (m === "cooling") return [
    { id: "junction", title: "li.c.junction", unit: "°C", x: "mA", series: [one("li.c.junction", "curve.ma", "curve.junction_c")] },
    { id: "lumen", title: "li.c.lumen", unit: "lm", x: "mA", series: [one("li.c.lumen", "curve.ma", "curve.lumen")] },
    ...(d.sweep ? [{ id: "fins", title: "li.c.sink" as MessageKey, unit: "°C", x: name("li.f.fins"), series: [one("li.c.sink", "sweep.fins", "sweep.sink_c")] }] : [])];
  if (m === "diffuser") {
    const cut = (k: string) => { const g = pick(d, k) as number[][], row = g[0]!, top = Math.max(...row); return row.map((v) => (100 * v) / top); }, x = list(d, "x_mm");
    return [{ id: "cut", title: "li.c.cut", unit: "%", x: "mm", series: [{ name: name("li.c.with"), x, y: cut("map") }, { name: name("li.c.without"), x, y: cut("bare"), dashed: true }] },
      { id: "angles", title: "li.c.angles", unit: "1/sr", x: "°", series: [one("li.c.angles", "angles.deg", "angles.per_sr")] }];
  }
  if (m === "plate") return [
    { id: "along", title: "li.c.along", unit: "", x: "mm", series: [one("li.o.graded", "x_mm", "along"), one("li.o.even", "x_mm", "along_even_dots", true)].slice(0, d.rounds && list(d, "rounds").length ? 2 : 1) },
    { id: "dots", title: "li.c.dots", unit: "%", x: "mm", series: [one("li.c.dots", "x_mm", "dots", false, 100)] }];
  if (m === "pipe") return [{ id: "sweep", title: "li.c.sweep", unit: "%", x: "mm", marks: [{ x: Number(d.safe_radius_mm), label: name("li.k.safe") }], series: [one("li.c.sweep", "sweep.radius_mm", "sweep.through", false, 100)] }];
  return [];
}

/** Bilinear value of a map at fractions u (columns) and v (rows). */
export function sample(g: number[][], u: number, v: number): number {
  const c = Math.min(g[0]!.length - 1, Math.max(0, u * (g[0]!.length - 1))), r = Math.min(g.length - 1, Math.max(0, v * (g.length - 1)));
  const i = Math.min(g[0]!.length - 2, Math.floor(c)), j = Math.min(g.length - 2, Math.floor(r)), a = c - i, b = r - j;
  return (g[j]![i]! * (1 - a) + g[j]![i + 1]! * a) * (1 - b) + (g[j + 1]![i]! * (1 - a) + g[j + 1]![i + 1]! * a) * b;
}
