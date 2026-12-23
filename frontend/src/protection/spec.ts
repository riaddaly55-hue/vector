/** Inputs, headline values and charts of each view of the protection lab. */
import type { Series } from "../flight/LineChart";
import type { MessageKey } from "../i18n/messages";
import { at, f, fill, type Field, type Head, type Plot } from "../lab/form";
import { list, type Data } from "../sensors/spec";

export const MODES = ["cushion", "strike", "crush", "laminate", "wall", "blanket", "spacing", "seal", "enclosure", "gasket"] as const;
export type Mode = (typeof MODES)[number];
/** Keys of the libraries in the backend package ``vector.protection``. */
export const FOAMS = ["eps20", "eps40", "eps60", "epp30", "epp60", "epp90", "pe35", "eva100", "pu30", "pur80", "al8"];
export const METALS = ["steel", "steel355", "steel_hard", "stainless", "al6061", "al6063", "ti64", "pc", "glass"];
export const PLIES = ["t300", "as4", "im7", "carbon_cloth", "eglass", "glass_cloth", "kevlar"];
export const LAYERS = ["aerogel", "vip", "pir", "xps", "eps", "mineral_wool", "ceramic_fibre", "silica_felt", "cork", "wood", "plywood", "gypsum", "brick", "concrete", "glass", "pc", "abs", "silicone", "gfrp", "steel", "stainless", "aluminium", "foil", "air_gap"];
export const SOLIDS = ["fr4", "polyimide", "ptfe", "pet", "pc", "abs", "nylon", "silicone", "epoxy", "alumina", "glass"];
export const GASKETS = ["rubber", "rubber_hard", "fibre", "fibre_thick", "graphite", "spiral", "aluminium", "copper"];
export const RUBBERS = ["nbr", "hnbr", "epdm", "fkm", "vmq", "cr"];
const NUMERIC = new Set(["category", "degree"]);

export const SPEC: Record<Mode, Field[]> = {
  cushion: [f("foam", "epp60", { options: FOAMS }), f("mass_kg", "5"), f("drop_m", "1"), f("thick_mm", "30"), f("area_cm2", "100"), f("ball_mm", ""), f("limit_g", "100")],
  strike: [f("shape", "plate", { options: ["plate", "beam"] }), f("material", "steel", { options: METALS }), f("length_mm", "200"), f("width_mm", "200"), f("thick_mm", "8"), f("ball", "steel_hard", { options: METALS }), f("ball_mm", "10"), f("drop_m", "0.05")],
  crush: [f("shape", "round", { options: ["round", "square"] }), f("material", "steel", { options: METALS.filter((k) => k !== "pc" && k !== "glass") }), f("size_mm", "50"), f("wall_mm", "1.5"), f("length_mm", "200"), f("mass_kg", "300"), f("drop_m", "1.5")],
  laminate: [f("ply", "t300", { options: PLIES }), f("angles", "0 45 -45 90 90 -45 45 0", { list: true, many: true }), f("ply_mm", ""), f("nx", "100"), f("ny", "0"), f("nxy", "0"), f("mx", "0"), f("my", "0"), f("mxy", "0"), f("cooled_k", "0"), f("rule", "tsai_wu", { options: ["tsai_wu", "max_stress", "hashin"] })],
  wall: [f("layers", "gypsum 12.5\nmineral_wool 100\nbrick 100", { rows: 2 }), f("hot_c", "20"), f("cold_c", "-10"), f("hot_h", "7.7"), f("cold_h", "25"), f("hot_humid", "0.5"), f("cold_humid", "0.8"), f("area_m2", "1"), f("limit_c", ""), f("start_c", ""), f("minutes", "60")],
  blanket: [f("hot_c", "20"), f("cold_c", "-196"), f("shields", "10"), f("foil_e", "0.03"), f("wall_e", "0.2"), f("contact", "0.05"), f("pressure_pa", "0.001")],
  spacing: [f("material", "fr4", { options: SOLIDS }), f("working_v", "230"), f("mains_v", ""), f("category", "2", { options: ["1", "2", "3", "4"] }), f("degree", "2", { options: ["1", "2", "3"] }), f("cti", ""), f("altitude_m", "0"), f("reinforced", "0", { check: true }), f("sheet_mm", "0.4")],
  seal: [f("kind", "piston", { options: ["piston", "rod", "face"] }), f("bore_mm", "50"), f("cord_mm", "3.53"), f("inner_mm", ""), f("depth_mm", ""), f("width_mm", ""), f("gap_mm", "0.05"), f("rubber", "nbr", { options: RUBBERS }), f("shore", ""), f("bar", "10"), f("low_c", "-10"), f("high_c", "60")],
  enclosure: [f("solid", "6", { options: ["0", "1", "2", "3", "4", "5", "6", "X"] }), f("water", "7", { options: ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "X"] }), ...at(["0", "1", "2", "3", "4", "5", "6", "X"], f("depth_m", "1")), f("length_mm", "160"), f("width_mm", "100"), f("seal_n_mm", "2"), f("pitch_mm", "60"), f("cover_mm", "4"), f("cover_gpa", "69"), f("flange_mm", "12")],
  gasket: [f("material", "fibre", { options: GASKETS }), f("inner_mm", "100"), f("outer_mm", "130"), f("bar", "10"), f("temp_c", "20"), f("screws", "8"), f("allowed_mpa", "170")],
};
export const plain = (x: Field) => x.options?.every((o) => /^[\dX]$/.test(o)) ?? false;

/** Lines of "material thickness" of the wall view; the others are plain numbers. */
export function bodyOf(m: Mode, value: (f: Field) => string): { body: Data } | { wrong: Field } {
  if (m !== "wall") return fill(SPEC[m], value, NUMERIC);
  const [layers, ...rest] = SPEC.wall as [Field, ...Field[]], made = fill(rest, value);
  if ("wrong" in made) return made;
  const rows = value(layers).split("\n").filter((l) => l.trim()).map((l) => l.trim().toLowerCase().split(/[\s,;:]+/));
  if (!rows.length || rows.some((r) => r.length !== 2 || !LAYERS.includes(r[0]!) || !(Number(r[1]) > 0))) return { wrong: layers };
  return { body: { layers: rows.map((r) => [r[0]!, Number(r[1])]), ...made.body } };
}
export const START = {
  strike: { beam: { length_mm: "150", width_mm: "10", thick_mm: "10" }, plate: { length_mm: "200", width_mm: "200", thick_mm: "8" } },
  seal: { piston: { bore_mm: "50", cord_mm: "3.53" }, rod: { bore_mm: "20", cord_mm: "2.62" }, face: { bore_mm: "60", cord_mm: "2.62" } },
};

const low = (limit: number) => (v: number) => v < limit;
export const HEADS: Record<Mode, Head[]> = {
  cushion: [["peak_g", "g"], ["crush_mm", "mm"], ["strain", "%", (v) => v > 0.65], ["stop_ms", "ms"], ["speed", "m/s"], ["rebound", "m/s"], ["least_mm", "mm"], ["hic15", ""]],
  strike: [["force_n", "N"], ["contact_us", "µs"], ["deflection_mm", "mm"], ["stress_mpa", "MPa"], ["yield_mpa", "MPa"], ["contact_mpa", "MPa"], ["left_mm", "mm", (v) => v > 0], ["rebound", "m/s"]],
  crush: [["mean_n", "N"], ["first_n", "N"], ["crush_mm", "mm"], ["most_mm", "mm"], ["g", "g"], ["per_kg_j", "J/kg"], ["tube_kg", "kg"], ["left_speed", "m/s", (v) => v > 0]],
  laminate: [["ex", "GPa"], ["ey", "GPa"], ["gxy", "GPa"], ["nuxy", ""], ["first_factor", "×", low(1)], ["last_factor", "×", low(1)], ["thick_mm", "mm"], ["kg_m2", "kg/m²"]],
  wall: [["u", "W/(m² K)"], ["r", "m² K/W"], ["watt", "W"], ["dew_c", "°C"], ["heat.reached_min", "min"], ["heat.final_c", "°C"]],
  blanket: [["flux", "W/m²"], ["bare", "W/m²"], ["effective_emissivity", ""]],
  spacing: [["clearance_mm", "mm"], ["creepage_mm", "mm"], ["designed_impulse_v", "V"], ["cti", ""], ["group", ""], ["clear_breakdown_v", "V"], ["sheet_kv", "kV"], ["sheet_reserve", "×", low(1)]],
  seal: [["squeeze", "%"], ["fill", "%"], ["stretch", "%"], ["force_n", "N"], ["contact_mpa", "MPa"], ["gap_allowed", "mm"], ["depth_mm", "mm"], ["width_mm", "mm"], ["inner_mm", "mm"]],
  enclosure: [["count", ""], ["each_n", "N"], ["total_n", "N"], ["bow_mm", "mm", (v) => v > 0.1], ["bar", "bar"], ["press_mm", "mm"], ["press_mpa", "MPa"]],
  gasket: [["need_n", "N"], ["each_n", "N"], ["thread", "mm"], ["seat_n", "N"], ["lift_n", "N"], ["grip_n", "N"], ["pitch_mm", "mm"], ["gasket_mpa", "MPa"]],
};
export const SHARE = /^(strain|squeeze|fill|stretch)$/;

/** Only the points that have a value. */
function some(name: string, x: number[], y: (number | null)[], dashed = false): Series {
  const ok = x.map((_, i) => i).filter((i) => typeof y[i] === "number" && Number.isFinite(y[i]));
  return { name, x: ok.map((i) => x[i]!), y: ok.map((i) => y[i]!), dashed };
}

export function plots(m: Mode, d: Data, name: (k: MessageKey) => string): Plot[] {
  const one = (label: MessageKey, x: string, y: string, dashed = false): Series => some(name(label), list(d, x), list(d, y), dashed);
  if (m === "cushion") return [
    { id: "pulse", title: "pr.c.pulse", unit: "g", x: "ms", series: [one("pr.c.pulse", "pulse.ms", "pulse.g")] },
    { id: "thick", title: "pr.c.thick", unit: "g", x: "mm", series: [one("pr.c.thick", "sweep.mm", "sweep.g")] },
    { id: "foam", title: "pr.c.foam", unit: "MPa", x: "", series: [one("pr.c.foam", "stress.strain", "stress.mpa")] }];
  if (m === "strike") return [
    { id: "force", title: "pr.c.force", unit: "N", x: "µs", series: [one("pr.c.force", "waves.us", "waves.n")] },
    { id: "middle", title: "pr.c.middle", unit: "µm", x: "µs", series: [one("pr.c.middle", "waves.us", "waves.um")] },
    { id: "bend", title: "pr.c.bend", unit: "MPa", x: "µs", series: [one("pr.c.bend", "waves.us", "waves.mpa")] }];
  if (m === "crush") return [
    { id: "used", title: "pr.c.used", unit: "mm", x: "mm", series: [one("pr.c.used", "sweep.mm", "sweep.crush_mm")] },
    { id: "mean", title: "pr.c.mean_g", unit: "g", x: "mm", series: [one("pr.c.mean_g", "sweep.mm", "sweep.g")] }];
  if (m === "wall") return [
    ...(d.heat ? [{ id: "heat", title: "pr.c.heat" as MessageKey, unit: "°C", x: "min", series: [one("pr.c.heat", "heat.minutes", "heat.face_c"), some(name("pr.f.limit_c"), list(d, "heat.minutes"), list(d, "heat.minutes").map(() => Number((d.heat as Data).limit_c)), true)] }] : []),
    ...(d.vapour_pa ? [{ id: "vapour", title: "pr.c.vapour" as MessageKey, unit: "Pa", x: name("pr.c.joint"), series: [one("pr.c.vapour", "damp.at", "damp.pa"), one("pr.c.saturated", "damp.at", "damp.full", true)] }] : [])];
  if (m === "blanket") return [
    { id: "count", title: "pr.c.count", unit: "W/m²", x: "", series: [one("pr.c.count", "sweep.shields", "sweep.flux")] },
    { id: "gas", title: "pr.c.gas", unit: "W/m²", x: "log₁₀ Pa", series: [one("pr.c.gas", "gas.log_pa", "gas.flux")] }];
  if (m === "spacing") return [
    { id: "creep", title: "pr.c.creep", unit: "mm", x: "V", series: [one("pr.c.creep", "curve.v", "curve.creep")] },
    { id: "air", title: "pr.c.air", unit: "kV", x: "mm", series: [one("pr.c.air", "air.mm", "air.kv")] }];
  if (m === "enclosure") return [{ id: "bow", title: "pr.c.bow", unit: "mm", x: "mm", series: [one("pr.c.bow", "sweep.mm", "sweep.bow")] }];
  if (m === "gasket") return [{ id: "need", title: "pr.c.need", unit: "N", x: "bar", series: [one("pr.h.need_n", "sweep.bar", "sweep.need_n"), one("pr.h.seat_n", "sweep.bar", "sweep.seat_n", true)] }];
  return [];
}

/** Value of a sampled course at a time, between its points. */
export function along(x: number[], y: number[], at: number): number {
  if (at <= x[0]!) return y[0]!;
  const i = x.findIndex((v) => v >= at);
  if (i < 0) return y[y.length - 1]!;
  const a = x[i - 1]!, b = x[i]!;
  return y[i - 1]! + ((at - a) / (b - a || 1)) * (y[i]! - y[i - 1]!);
}
