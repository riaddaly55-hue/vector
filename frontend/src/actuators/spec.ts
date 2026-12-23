/** Inputs, headline results and helpers for each calculation of the actuator workspace. */
import type { MessageKey } from "../i18n/messages";

export type Data = Record<string, unknown>;
export const MODES = ["motor", "servo", "gear_pair", "planetary", "cycloidal", "harmonic", "ball_screw", "lead_screw", "belt", "series_elastic", "shaft", "bearing", "key", "coupling", "universal_joint", "cable", "bellows"] as const;
export type Mode = (typeof MODES)[number];
const ELEMENTS: Mode[] = ["key", "coupling", "universal_joint", "cable", "bellows"];
export const toolOf = (m: Mode): string => (ELEMENTS.includes(m) ? "element" : m);

export interface Field {
  key: string; label: MessageKey; init: string;
  options?: [value: string, label: string][]; numeric?: boolean;
  /** numbers per line of a text area; `single`: one line only */
  rows?: number; single?: boolean;
  /** belongs to the nested motor of a servo axis */
  motor?: boolean;
}
const f = (key: string, init: string, more: Partial<Field> = {}): Field => ({ key, init, label: `ac.f.${key}` as MessageKey, ...more });
const named = (...v: string[]): [string, string][] => v.map((k) => [k, `ac.o.${k}`]);
const plain = (...v: string[]): [string, string][] => v.map((k) => [k, k]);
const MOTOR = [f("voltage_v", "24"), f("resistance_ohm", "0.3"), f("kt_nm_a", "0.03"), f("no_load_a", "0.14")];

export const SPEC: Record<Mode, Field[]> = {
  motor: [...MOTOR, f("load_nm", "0.1"), f("r_winding_housing", "2"), f("r_housing_ambient", "5"), f("winding_max_c", "125"), f("ambient_c", "25"), f("heating_s", "3000")],
  servo: [...MOTOR.map((m) => ({ ...m, motor: true })), f("inertia_kg_m2", "0.00001", { motor: true }), f("ratio", "50"), f("efficiency", "0.8"), f("load_inertia_kg_m2", "0.5"), f("friction_nm", "0.5"), f("gravity_nm", "3"), f("angle_deg", "90"), f("time_s", "0.6"), f("dwell_s", "0.5")],
  gear_pair: [f("z1", "20"), f("z2", "50"), f("module_mm", "3"), f("face_width_mm", "35"), f("torque_nm", "120"), f("rpm", "1450"), f("x1", "0"), f("x2", "0"), f("helix_deg", "0"), f("material", "case_hardened", { options: named("case_hardened", "through_hardened", "normalized") }), f("hardness", "700"), f("quality", "6"), f("application_factor", "1.25"), f("life_h", "20000")],
  planetary: [f("sun", "30"), f("planet", "18"), f("planets", "3"), f("module_mm", "1"), f("fixed", "ring", { options: named("ring", "sun", "carrier") }), f("input", "sun", { options: named("sun", "ring", "carrier") }), f("torque_nm", "2"), f("rpm", "1000")],
  cycloidal: [f("lobes", "14"), f("pin_circle_d_mm", "80"), f("pin_d_mm", "7"), f("eccentricity_mm", "1.5"), f("width_mm", "10"), f("discs", "2", { options: plain("1", "2", "3"), numeric: true }), f("torque_nm", "40"), f("rpm", "1500")],
  harmonic: [f("flex_teeth", "160"), f("rated_torque_nm", "40"), f("segments", "35 20 1\n15 40 2\n0 0 1", { rows: 3, label: "ac.f.segments_harmonic" })],
  ball_screw: [f("diameter_mm", "20"), f("lead_mm", "10"), f("root_mm", "17"), f("dynamic_load_n", "12000"), f("force_n", "1000"), f("speed_m_s", "0.2"), f("length_mm", "600"), f("mount", "fixed-supported", { options: plain("fixed-fixed", "fixed-supported", "supported-supported", "fixed-free") })],
  lead_screw: [f("major_mm", "20"), f("pitch_mm", "4"), f("starts", "1"), f("force_n", "1000"), f("friction", "0.12"), f("thread_half_angle_deg", "15")],
  belt: [f("pitch_mm", "5"), f("z1", "20"), f("z2", "44"), f("center_mm", "161.3"), f("torque_nm", "2"), f("rpm", "1000"), f("width_mm", "15"), f("allowable_n_per_mm", "20")],
  series_elastic: [f("stiffness_nm_rad", "300"), f("motor_inertia_kg_m2", "0.00001"), f("ratio", "50"), f("motor_torque_nm", "1"), f("motor_rpm", "5000"), f("torque_nm", "20")],
  shaft: [f("segments", "40 20\n60 28\n50 32\n50 20", { rows: 2 }), f("bearings", "15 185", { rows: 2, single: true }), f("loads", "75 -1800 0\n125 600 900", { rows: 3 }), f("torque_nm", "50"), f("fillet_mm", "1.5"), f("sut_mpa", "700"), f("sy_mpa", "500")],
  bearing: [f("kind", "ball", { options: named("ball", "roller") }), f("dynamic_load_n", "30000"), f("static_load_n", "16000"), f("radial_n", "3000"), f("axial_n", "1000"), f("rpm", "1500"), f("mean_diameter_mm", "50"), f("viscosity_mm2_s", "20"), f("contamination", "0.5")],
  key: [f("shaft_mm", "25"), f("torque_nm", "100"), f("length_mm", "30"), f("yield_mpa", "235")],
  coupling: [f("torque_nm", "20"), f("rated_nm", "50"), f("service_factor", "1.5"), f("parallel_mm", "0.1"), f("allowed_parallel_mm", "0.2"), f("angular_deg", "0.3"), f("allowed_angular_deg", "1")],
  universal_joint: [f("angle_deg", "30"), f("rpm", "600")],
  cable: [f("diameter_mm", "2"), f("tension_n", "300"), f("length_mm", "800"), f("wrap_deg", "180"), f("friction", "0.12"), f("pulley_mm", "50"), f("breaking_n", "3000")],
  bellows: [f("inner_mm", "40"), f("outer_mm", "70"), f("stroke_mm", "120"), f("wall_mm", "1"), f("compressed_length_mm", "40")],
};

/** Headline tiles: path in the result, label, unit, and the value below which it is not enough. */
type Head = [path: string, label: MessageKey, unit: string, limit?: number];
export const HEADS: Record<Mode, Head[]> = {
  motor: [["characteristics.no_load_rpm", "ac.h.no_load", "rpm"], ["characteristics.stall_torque_nm", "ac.h.stall", "N·m"], ["characteristics.max_efficiency", "ac.h.best_eta", "%"], ["nominal.torque_nm", "ac.h.cont", "N·m"], ["load.winding_c", "ac.h.winding", "°C"], ["load.continuous_ok", "ac.c.cont", ""]],
  servo: [["size.peak_motor_torque_nm", "ac.h.peak", "N·m"], ["size.current_margin", "ac.h.margin", "×", 1], ["size.voltage_needed_v", "ac.h.volts", "V"], ["simulation.max_error_deg", "ac.h.error", "°"]],
  gear_pair: [["geometry.center_distance", "ac.h.centre", "mm"], ["geometry.eps_alpha", "ac.h.contact", "", 1], ["min_SH", "ac.h.sh", "", 1], ["min_SF", "ac.h.sf", "", 1]],
  planetary: [["ratio", "ac.h.ratio", ": 1"], ["efficiency", "ac.h.eta", "%"], ["tooth_force_n", "ac.h.tooth", "N"], ["center_distance_mm", "ac.h.centre", "mm"]],
  cycloidal: [["ratio", "ac.h.ratio", ": 1"], ["output_rpm", "ac.h.out_rpm", "rpm"], ["max_pin_force_n", "ac.h.pinf", "N"], ["pin_pressure_mpa", "ac.h.press", "MPa"], ["loaded_pins", "ac.h.pins", ""]],
  harmonic: [["ratio", "ac.h.ratio", ": 1"], ["life_h", "ac.h.life", "h"], ["average_torque_nm", "ac.h.mean", "N·m"], ["average_input_rpm", "ac.h.wave", "rpm"]],
  ball_screw: [["torque_nm", "ac.h.drive", "N·m"], ["efficiency", "ac.h.eta", "%"], ["life_h", "ac.h.life", "h"], ["permissible_axial_n", "ac.h.buck", "N"], ["permissible_rpm", "ac.h.crit", "rpm"], ["checks.critical_speed", "ac.h.speed_ok", ""], ["checks.buckling", "ac.h.load_ok", ""]],
  lead_screw: [["raise_nm", "ac.h.raise", "N·m"], ["lower_nm", "ac.h.lower", "N·m"], ["efficiency", "ac.h.eta", "%"], ["self_locking", "ac.h.lock", "?"]],
  belt: [["ratio", "ac.h.ratio", ": 1"], ["belt_length_mm", "ac.h.belt", "mm"], ["teeth_in_mesh", "ac.h.mesh", "", 6], ["safety", "ac.h.safety", "", 1], ["effective_tension_n", "ac.h.tension", "N"], ["output_rpm", "ac.h.out_rpm", "rpm"]],
  series_elastic: [["torque_bandwidth_hz", "ac.h.bw", "Hz"], ["deflection_deg", "ac.h.twist", "°"], ["locked_output_resonance_hz", "ac.h.res", "Hz"], ["torque_resolution_nm", "ac.h.step", "N·m"]],
  shaft: [["min_goodman", "ac.h.fat", "", 1], ["min_yield", "ac.h.yld", "", 1], ["max_deflection_mm", "ac.h.defl", "mm"], ["critical_speed_rpm", "ac.h.critn", "rpm"]],
  bearing: [["equivalent_load_n", "ac.h.p", "N"], ["L10_h", "ac.h.l10", "h"], ["life_h", "ac.h.life", "h"], ["static_safety", "ac.h.s0", "", 1]],
  key: [["n_shear", "ac.h.shear", "", 1], ["n_bearing", "ac.h.bear", "", 1], ["width_mm", "ac.f.width_mm", "mm"], ["force_n", "ac.f.force_n", "N"]],
  coupling: [["design_torque_nm", "ac.h.need", "N·m"], ["utilisation", "ac.h.used", "%"], ["torque_ok", "ac.h.torque_ok", ""], ["misalignment_ok", "ac.h.align_ok", ""]],
  universal_joint: [["max_angle_error_deg", "ac.h.lead", "°"], ["ripple", "ac.h.vary", "%"]],
  cable: [["output_tension_n", "ac.h.tout", "N"], ["efficiency", "ac.h.eta", "%"], ["safety", "ac.h.safety", "", 5]],
  bellows: [["folds", "ac.h.folds", ""], ["stroke_available_mm", "ac.h.stroke", "mm"]],
};

export function pick(d: Data, path: string): unknown {
  return path.split(".").reduce<unknown>((o, k) => (o !== null && typeof o === "object" ? (o as Data)[k] : undefined), d);
}

/** Lines of `n` numbers separated by spaces or commas; null when a line does not fit. */
export function parseRows(text: string, n: number): number[][] | null {
  const rows = text.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => l.split(/[\s,;]+/).map(Number));
  return rows.length > 0 && rows.every((r) => r.length === n && r.every(Number.isFinite)) ? rows : null;
}

/** Every scalar of a result with a readable name; curves and outlines are left out. */
export function flatten(d: Data, head = ""): [string, number | string | boolean][] {
  return Object.entries(d).flatMap(([k, v]): [string, number | string | boolean][] => {
    const name = head ? `${head} · ${k.replaceAll("_", " ")}` : k.replaceAll("_", " ");
    if (v === null || k === "assumed" || k === "outlines") return [];
    if (Array.isArray(v)) return v.length <= 4 && v.length > 0 ? flatten(Object.fromEntries(v.map((x, i) => [String(i + 1), x])), name) : [];
    if (typeof v === "object") return flatten(v as Data, name);
    return [[name, v as number | string | boolean]];
  });
}
