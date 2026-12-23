/** Inputs, headline values and charts of each view of the materials test lab. */
import type { MessageKey } from "../i18n/messages";
import { at, f, fill, type Field, type Head, type Plot } from "../lab/form";
import { list, type Data } from "../sensors/spec";

export const MODES = ["tensile", "rheology", "process", "melt_spin", "dry_spin", "peel", "lap", "ageing", "relax", "plan", "compare", "effects"] as const;
export type Mode = (typeof MODES)[number];
/** Keys of the libraries in the backend package ``vector.testlab``. */
export const POLYMERS = ["pp", "hdpe", "ps", "abs", "pa6", "pet", "pla", "pc", "tpu"];
export const SOLVENTS = ["water", "ethanol", "acetone", "dmf", "ethyl_acetate"];
export const GLUES = ["epoxy", "epoxy_tough", "acrylic", "pu", "cyano", "hot_melt", "silicone"];
export const SHEETS = ["al6061", "al2024", "steel", "stainless", "ti64", "cfrp", "gfrp", "pc", "abs", "wood"];
const csv = f("csv", "", { rows: 4, text: true });

export const SPEC: Record<Mode, Field[]> = {
  tensile: [f("show", "metal", { options: ["metal", "plastic", "rubber", "brittle"] }), csv, f("area_mm2", ""), f("length_mm", ""), f("method", "auto", { options: ["auto", "iso"] }), f("offset", "0.002")],
  rheology: [f("law", "auto", { options: ["auto", "newton", "power", "cross", "carreau", "bingham", "casson", "herschel"] }), csv, f("shift", "arrhenius", { options: ["arrhenius", "wlf"] }), f("rate", "100"), f("temp_c", "")],
  process: [f("shape", "pipe", { options: ["pipe", "slit"] }), f("polymer", "pp", { options: POLYMERS }), f("melt_c", ""), f("size_mm", "2"), ...at(["slit"], f("width_mm", "50")), f("length_mm", "20"), f("flow_cm3_s", "1"), f("wall_mm", "2")],
  melt_spin: [f("polymer", "pet", { options: POLYMERS }), f("melt_c", ""), f("hole_mm", "0.3"), f("g_min", "1.5"), f("speed_m_min", "1000"), f("length_m", "3"), f("air_c", "20"), f("cross_m_s", "0.3")],
  dry_spin: [f("solvent", "acetone", { options: SOLVENTS }), f("solid", "0.25"), f("d_um", "100"), f("speed_m_min", "200"), f("air_c", "80"), f("start_c", "25"), f("diffusion", "1e-10"), f("chi", "0.45"), f("cross_m_s", "0.5"), f("humid", "0"), f("left", "0.05")],
  peel: [f("kind", "strap", { options: ["strap", "t"] }), csv, f("width_mm", "25"), ...at(["strap"], f("angle", "180")), f("skip_mm", "25")],
  lap: [f("glue", "epoxy_tough", { options: GLUES }), f("sheet1", "al6061", { options: SHEETS }), f("sheet2", "al6061", { options: SHEETS }), f("t1_mm", "1.6"), f("t2_mm", "1.6"), f("overlap_mm", "12.5"), f("width_mm", "25"), f("line_mm", ""), f("load_n", "2000"), f("double", "0", { check: true })],
  ageing: [f("kind", "auto", { options: ["auto", "zero", "first", "root"] }), csv, f("limit", "0.5"), f("use_c", "40")],
  relax: [csv, f("hours", "24"), f("stress_mpa", "1")],
  plan: [f("design", "full", { options: ["full", "three", "fraction", "curve", "latin"] }), f("factors", "temperature 190 230 °C\nspeed 20 60 mm/s\nlayer 0.1 0.3 mm", { rows: 3 }), f("test", "general", { options: ["general", "tensile", "peel", "lap", "viscosity", "ageing", "impact"] }), f("response", "strength", { list: true }), f("differ", "2"), f("repeats", ""), f("blocks", "2"), ...at(["latin"], f("runs", "12")), f("seed", "1")],
  compare: [csv, f("labs", "0", { check: true }), f("weibull", "0", { check: true })],
  effects: [csv, f("response", "", { list: true })],
};
export const plain = () => false;

/** Factors are lines of "name low high unit"; the name of the result is a text. */
export function bodyOf(m: Mode, value: (f: Field) => string): { body: Data } | { wrong: Field } {
  const words = SPEC[m].filter((x) => x.key === "factors" || x.key === "response"), made = fill(SPEC[m].filter((x) => !words.includes(x)), value);
  if ("wrong" in made) return made;
  for (const x of words) {
    if (x.key === "response") { if (value(x).trim()) made.body.response = value(x).trim(); continue; }
    const rows = value(x).split("\n").filter((l) => l.trim()).map((l) => /^\s*(.+?)[\s,;]+(-?[\d.]+)[\s,;]+(-?[\d.]+)(?:[\s,;]+(\S+))?\s*$/.exec(l));
    if (!rows.length || rows.some((r) => !r || !(Number(r[3]) > Number(r[2])))) return { wrong: x };
    made.body.factors = rows.map((r) => ({ name: r![1]!, low: Number(r![2]), high: Number(r![3]), unit: r![4] ?? "" }));
  }
  return made;
}
export const START = {
  plan: {
    curve: { factors: "temperature 190 230 °C\nspeed 20 60 mm/s", blocks: "1" }, three: { factors: "temperature 190 230 °C\nspeed 20 60 mm/s", blocks: "2" },
    fraction: { factors: "temperature 190 230 °C\nspeed 20 60 mm/s\nlayer 0.1 0.3 mm\nfan 0 100 %\nfill 20 80 %", blocks: "2" }, latin: { factors: "temperature 190 230 °C\nspeed 20 60 mm/s", blocks: "1" },
    full: { factors: "temperature 190 230 °C\nspeed 20 60 mm/s\nlayer 0.1 0.3 mm", blocks: "2" },
  },
};

const low = (limit: number) => (v: number) => v < limit;
export const HEADS: Record<Mode, Head[]> = {
  tensile: [["e_mpa", "MPa"], ["proof_mpa", "MPa"], ["yield_mpa", "MPa"], ["strength_mpa", "MPa"], ["break_pct", "%"], ["tough_mj", "MJ/m³"], ["resilience_mj", "MJ/m³"], ["n", ""]],
  rheology: [["asked_pa_s", "Pa·s"], ["eta0", "Pa·s"], ["tau0", "Pa"], ["n", ""], ["thinning", "×"], ["ea_kj", "kJ/mol"], ["c1", ""], ["c2", "K"], ["rms", "%"]],
  process: [["bar", "bar"], ["wall_kpa", "kPa", (v) => v > 100], ["wall_rate", "1/s"], ["wall_pa_s", "Pa·s"], ["heat_k", "K", (v) => v > 20], ["cool_s", "s"], ["mean_m_s", "m/s"], ["melt_c", "°C"]],
  melt_spin: [["d_um", "µm"], ["dtex", "dtex"], ["ratio", "×"], ["freeze_m", "m"], ["stress_mpa", "MPa"], ["force_mn", "mN"], ["end_c", "°C"]],
  dry_spin: [["dry_s", "s"], ["dry_m", "m"], ["end_um", "µm"], ["left", "%"], ["coldest_c", "°C"], ["boil_c", "°C"]],
  peel: [["n_mm", "N/mm"], ["g_j_m2", "J/m²"], ["mean_n", "N"], ["least_n", "N"], ["most_n", "N"], ["used_mm", "mm", low(100)]],
  lap: [["holds_n", "N"], ["reserve", "×", low(3)], ["mean_mpa", "MPa"], ["shear_mpa", "MPa"], ["peel_mpa", "MPa"], ["sheet1_mpa", "MPa"], ["sheet2_mpa", "MPa"], ["line_mm", "mm"]],
  ageing: [["life_h", "h"], ["life_years", "a"], ["low_h", "h"], ["high_h", "h"], ["ea_kj", "kJ/mol"], ["rms", "%"], ["far_k", "K", (v) => v > 25]],
  relax: [["start_mpa", "MPa"], ["at_mpa", "MPa"], ["kept", "%"], ["creep_pct", "%"], ["damping", ""], ["damping_hz", "Hz"], ["rms", "%"]],
  plan: [["total", ""], ["settings", ""], ["repeats", "", low(3)], ["chance", "%", low(0.8)], ["resolution", ""]],
  compare: [["f", ""], ["p", ""], ["precision.r", ""], ["precision.big_r", ""]],
  effects: [["mean", ""], ["s", ""], ["r2", "%"], ["df", "", low(3)], ["best_value", ""]],
};
export const SHARE = /^(rms|left|kept|chance|r2)$/;

export function plots(m: Mode, d: Data, name: (k: MessageKey) => string): Plot[] {
  const one = (label: MessageKey, x: string, y: string, dashed = false) => ({ name: name(label), x: list(d, x), y: list(d, y), dashed });
  if (m === "process") return [
    { id: "flow", title: "tl.c.flow", unit: "bar", x: "cm³/s", series: [one("tl.c.flow", "sweep.cm3_s", "sweep.bar")] },
    { id: "cooling", title: "tl.c.cooling", unit: "s", x: "mm", series: [one("tl.c.cooling", "cooling.mm", "cooling.s")] }];
  if (m === "melt_spin") return [
    { id: "warm", title: "tl.c.warm", unit: "°C", x: "m", series: [one("tl.c.warm", "line.m", "line.c")] },
    { id: "speed", title: "tl.c.speed", unit: "m/min", x: "m", series: [one("tl.c.speed", "line.m", "line.m_min")] },
    { id: "pull", title: "tl.c.pull", unit: "MPa", x: "m", series: [one("tl.c.pull", "line.m", "line.mpa")] }];
  if (m === "dry_spin") return [
    { id: "wet", title: "tl.c.wet", unit: "", x: "s", series: [one("tl.c.core", "line.s", "line.core"), one("tl.c.skin", "line.s", "line.skin", true)] },
    { id: "warm", title: "tl.c.warm", unit: "°C", x: "s", series: [one("tl.c.warm", "line.s", "line.c")] }];
  if (m === "lap") return [{ id: "overlap", title: "tl.c.overlap", unit: "N", x: "mm", series: [one("tl.c.overlap", "sweep.mm", "sweep.n")] }];
  if (m === "relax") return [
    { id: "creep", title: "tl.c.creep", unit: "%", x: "log₁₀ s", series: [one("tl.c.creep", "line.log_s", "line.creep")] },
    { id: "swing", title: "tl.c.swing", unit: "MPa", x: "log₁₀ Hz", series: [one("tl.c.stored", "swing.log_hz", "swing.stored"), one("tl.c.lost", "swing.log_hz", "swing.lost", true)] },
    { id: "damp", title: "tl.c.damp", unit: "", x: "log₁₀ Hz", series: [one("tl.c.damp", "swing.log_hz", "swing.damp")] }];
  return [];
}
