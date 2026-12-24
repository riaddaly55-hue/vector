/** Forms, headline values and charts of the machine lab: a whole robot arm, and its systems one by one. */
import type { Series } from "../flight/LineChart";
import type { MessageKey } from "../i18n/messages";
import { at, f, fill, type Field, type Head, type Plot } from "../lab/form";
import { list, pick, type Data } from "../sensors/spec";

export const MODES = ["arm", "control", "feedback", "power", "heat", "failures", "faults", "reliability", "stop", "slice", "mill"] as const;
export type Mode = (typeof MODES)[number];
const rows = (key: string, init: string, short = 6) => f(key, init, { rows: short, text: true, short });

/** Generic workpieces of the workshop views, by their main sizes. */
export const SHAPES = ["plate", "bracket", "pocket", "bushing"] as const;
const piece = [f("shape", "plate", { options: [...SHAPES] }), ...at(["plate", "bracket", "pocket"], f("length_mm", "60"), f("width_mm", "40")), ...at(["bushing"], f("outer_mm", "40")),
  f("height_mm", "12"), ...at(["bracket"], f("wall_mm", "6")), ...at(["plate", "pocket", "bushing"], f("bore_mm", "16")), ...at(["plate", "bracket"], f("hole_mm", "5"))];
const SIDES = ["+z", "-z", "+x", "-x", "+y", "-y"];

/** The part of a workshop form, as the CAD tools take it. */
export function partOf(b: Data): Data {
  const n = (k: string) => Number(b[k] ?? 0), [l, w, h, bore, hole] = [n("length_mm"), n("width_mm"), n("height_mm"), n("bore_mm"), n("hole_mm")];
  const features: Data[] = [], drill = (d: number, points: number[][], more: Data = {}) => { if (d > 0) features.push({ op: "hole", diameter: d, points, ...more }); };
  if (b.shape === "bushing") features.push({ op: "cylinder", radius: n("outer_mm") / 2, height: h });
  else features.push({ op: "box", x: l, y: w, z: h });
  if (b.shape === "bracket") {
    // everything above the foot goes, but for the wall at one end
    const wall = n("wall_mm");
    features.push({ op: "extrude", profile: { kind: "rect", width: l - wall, height: w, center: [wall / 2, 0] }, offset: -h / 2 + wall, distance: h, mode: "cut" });
    drill(hole, [[l / 4, -w / 4], [l / 4, w / 4]]);
  }
  if (b.shape === "plate") { const e = Math.max(1.5 * hole, 5); drill(hole, [-1, 1].flatMap((i) => [-1, 1].map((j) => [i * (l / 2 - e), j * (w / 2 - e)]))); }
  if (b.shape === "pocket") features.push({ op: "extrude", profile: { kind: "rect", width: l * 0.7, height: w * 0.6 }, offset: h / 2 - h * 0.6, distance: h, mode: "cut" });
  if (b.shape !== "bracket") drill(bore, [[0, 0]]);
  return { name: String(b.shape), features };
}
const PIECE = new Set(piece.map((x) => x.key));

export const SPEC: Record<Mode, Field[]> = {
  arm: [f("reach_mm", "450"), f("payload_kg", "1"), f("move_s", "1"), f("hours", "2"), f("sag_mm", ""), f("safety", "2"), f("person_m", "1.75"), f("literature", "0", { check: true })],
  control: [f("plant", "axis", { options: ["axis", "motor_speed", "custom"] }), ...at(["axis", "motor_speed"], f("inertia", "0.05"), f("friction", "0.1")),
    ...at(["motor_speed"], f("torque_nm_a", "0.05"), f("ohm", "0.5"), f("millihenry", "0.5")), ...at(["custom"], rows("num", "1", 1), rows("den", "1, 1, 0", 1)),
    f("crossover_hz", "3"), f("phase_margin_deg", "60"), f("dead_ms", "0")],
  feedback: [rows("a", "0 1\n19.62 0", 3), rows("b", "0\n4", 3), rows("q", "10 1", 1), rows("r", "1", 1), rows("start", "0.1 0", 1), f("end_s", "4")],
  power: [rows("loads", "drives, 40, 0.5, 160, 0.9\ncomputer, 6, 1, 10, 0.9\nsensors, 2, 1, 2, 0.85"), f("volts", "24"), f("hours", "2"),
    f("cell", "lightest", { options: ["lightest", "energy_18650", "power_18650", "energy_21700", "power_21700", "lfp_26650"] }), f("reserve", "0.2"), f("wire_m", "1"), f("drop_pct", "2"), f("ambient_c", "25")],
  heat: [rows("parts", "winding, 12, 40, 120, 0.5, 20\nhousing, 0, 250, 70\ndriver, 4, 30, 85\nframe, 0, 900"), rows("links", "winding, housing, 0.8\nhousing, frame, 1.5\ndriver, frame, 0.9\nframe, air, surface 0.12 0.2 0.9"), f("air_c", "25")],
  failures: [rows("parts", "shoulder motor, motor\ngearbox, gearbox\nholding brake, brake\narm, structure\nbattery, battery\ncontroller, controller\nencoder, sensor\nemergency stop, emergency_stop", 9), rows("own", "", 3)],
  faults: [rows("tree", "(motor_brake and gravity_load) or 2of(encoder_a, encoder_b, encoder_c) or (stop_button and watchdog)", 4), rows("events", "motor_brake, 0.001\ngravity_load, 0.5\nencoder_a, 0.01\nencoder_b, 0.01\nencoder_c, 0.01\nstop_button, 0.002\nwatchdog, 0.01", 8)],
  reliability: [rows("blocks", "motor, 5\ngearbox, 3\ndriver, 8\ncontroller, 4\nencoder, 10, 1, 2\nbattery, 12", 7), f("hours", "2000")],
  stop: [f("speed", "1"), f("brake", "4"), rows("delays_ms", "30, 20, 50", 1), f("allowed", ""),
    rows("states", "off, enable, ready\nready, start, moving\nmoving, done, ready\nmoving, fault, stopped\nmoving, stop, stopped\nready, fault, stopped\nready, stop, stopped\noff, fault, off\noff, stop, off\nstopped, reset, ready", 10)],
  slice: [...piece, f("plastic", "PLA", { options: ["PLA", "PETG", "ABS", "ASA", "TPU", "PA"] }), f("layer_mm", "0.2"), f("walls", "3"), f("infill", "0.2"), f("pattern", "gyroid", { options: ["gyroid", "grid", "cubic", "honeycomb", "rectilinear"] }), f("up", "+z", { options: SIDES }), f("supports", "0", { check: true })],
  mill: [...piece, f("material", "al6061-t6", { options: ["al6061-t6", "steel-1018", "pom"] }), f("tool_mm", "6"), f("flutes", "2"), f("step_down_mm", ""), f("up", "+z", { options: SIDES }), f("tabs", "1", { check: true })],
};
export function bodyOf(m: Mode, value: (f: Field) => string): ReturnType<typeof fill> {
  const made = fill(SPEC[m], value);
  if ("wrong" in made || (m !== "slice" && m !== "mill")) return made;
  const { material, ...rest } = Object.fromEntries(Object.entries(made.body).filter(([k]) => !PIECE.has(k)));
  return { body: { ...rest, part: { ...partOf(made.body), ...(material ? { material } : {}) } } };
}

const low = (limit: number) => (v: number) => v < limit;
export const HEADS: Record<Mode, Head[]> = {
  arm: [["mass_kg", "kg"], ["cost_usd", "USD"], ["design.height_mm", "mm"], ["design.thick_mm", "mm"]],
  control: [["gains.kp", ""], ["gains.ki", ""], ["gains.kd", ""], ["margins.phase_margin_deg", "°", low(30)], ["margins.gain_margin_db", "dB", low(6)], ["facts.overshoot", "%", (v) => v > 0.4], ["facts.settling_s", "s"]],
  feedback: [["reachable", ""], ["states", ""]],
  power: [["budget.mean_w", "W"], ["budget.peak_w", "W"], ["battery.wh", "Wh"], ["battery.kg", "kg"], ["battery.hours_with_reserve", "h"], ["battery.peak_a", "A"], ["wire.mm2", "mm²"], ["wire.fuse_a", "A"]],
  heat: [["watts", "W"]],
  failures: [["count.high", "", (v) => v > 0], ["count.medium", ""], ["count.low", ""], ["rpn_most", ""]],
  faults: [["top", ""], ["cut_count", ""]],
  reliability: [["survives", "%", low(0.9)], ["mean_life_h", "h"]],
  stop: [["stop_s", "s"], ["way", ""], ["way_delay", ""], ["logic.checked", ""]],
  slice: [["layers", ""], ["minutes", "min"], ["grams", "g"], ["metres", "m"], ["cost_usd", "USD"], ["share_filled", "%"]],
  mill: [["minutes", "min"], ["levels", ""], ["rpm", "1/min"], ["feed_mm_min", "mm/min"], ["power_kw", "kW"], ["left_mm3", "mm³", (v) => v > 5]],
};
export const SHARE = /^(facts\.overshoot|survives|share_filled)$/;

export function plots(m: Mode, d: Data, name: (k: MessageKey) => string): Plot[] {
  const one = (label: MessageKey, x: string, y: string, dashed = false, k = 1): Series => ({ name: name(label), x: list(d, x), y: list(d, y).map((v) => v * k), dashed });
  /** one line per column of a table over time */
  const many = (x: string, table: string, names: string[]): Series[] => {
    const t = list(d, x), rows = (pick(d, table) ?? []) as number[][];
    return names.map((n, i) => ({ name: n, x: t, y: rows.map((r) => r[i]!), dashed: i % 2 === 1 }));
  };
  if (m === "control") return [
    { id: "step", title: "mc.p.step", unit: "", x: "s", series: [one("mc.p.output", "course.t", "course.y")] },
    { id: "effort", title: "mc.p.effort", unit: "", x: "s", series: [one("mc.p.effort", "course.t", "course.u")] },
    { id: "gain", title: "mc.p.gain", unit: "dB", x: "log Hz", series: [{ name: name("mc.p.gain"), x: list(d, "bode.hz").map(Math.log10), y: list(d, "bode.db") }] },
    { id: "phase", title: "mc.p.phase", unit: "°", x: "log Hz", series: [{ name: name("mc.p.phase"), x: list(d, "bode.hz").map(Math.log10), y: list(d, "bode.phase") }] }];
  if (m === "feedback") return [
    { id: "states", title: "mc.p.states", unit: "", x: "s", series: many("course.t", "course.x", (d.names as string[]) ?? []) },
    { id: "effort", title: "mc.p.effort", unit: "", x: "s", series: many("course.t", "course.u", [name("mc.p.effort")]) }];
  if (m === "power") return [
    { id: "volts", title: "mc.p.volts", unit: "V", x: "h", series: [one("mc.p.volts", "battery.course.t", "battery.course.v")] },
    { id: "charge", title: "mc.p.charge", unit: "%", x: "h", series: [one("mc.p.charge", "battery.course.t", "battery.course.soc")] },
    { id: "cell", title: "mc.p.temp", unit: "°C", x: "h", series: [one("mc.p.temp", "battery.course.t", "battery.course.temp")] }];
  if (m === "heat") return [{ id: "temps", title: "mc.p.temp", unit: "°C", x: "s", series: many("course.t", "course.temps", ((d.parts ?? []) as { name: string }[]).map((p) => p.name)) }];
  if (m === "reliability") return [{ id: "life", title: "mc.p.life", unit: "%", x: "h", series: [one("mc.p.life", "curve.t", "curve.r", false, 100)] }];
  if (m === "stop") return [{ id: "speed", title: "mc.p.speed", unit: "", x: "s", series: [one("mc.p.speed", "course.t", "course.v")] }];
  return [];
}
