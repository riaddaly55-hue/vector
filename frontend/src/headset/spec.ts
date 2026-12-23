/** Inputs, headline values and charts of each view of the headset workspace. */
import type { Mark, Series } from "../flight/LineChart";
import type { MessageKey } from "../i18n/messages";
import { list, pick, type Data } from "../sensors/spec";

export const MODES = ["optics", "display", "overlay", "track", "microphones", "speaker", "radio", "fit", "surroundings"] as const;
export type Mode = (typeof MODES)[number];
export interface Field { key: string; init: string; options?: string[]; check?: boolean; list?: boolean; rows?: number; when?: string[] }
const f = (key: string, init: string, more: Partial<Field> = {}): Field => ({ key, init, ...more });
const at = (when: string[], ...fields: Field[]) => fields.map((x) => ({ ...x, when }));

export const SPEC: Record<Mode, Field[]> = {
  optics: [f("kind", "aspheric", { options: ["singlet", "aspheric", "eyepiece", "birdbath", "combiner"] }), f("focal_mm", "50"), f("lens_mm", "45"),
    ...at(["singlet", "aspheric"], f("glass", "pmma", { options: ["pmma", "polycarbonate", "coc", "n-bk7", "n-sf11", "n-lak22"] })),
    f("eye_relief_mm", "15"), f("pupil_mm", "4"), f("display_w_mm", "45"), f("display_h_mm", "45"), f("pixels_w", "1440"), f("pixels_h", "1440"), f("image_m", "2"),
    ...at(["combiner"], f("tilt_deg", "25")), ...at(["birdbath"], f("splitter_r", "0.5")), ...at(["birdbath", "combiner"], f("mirror_r", "0.5")),
    f("display_nits", "500"), ...at(["birdbath", "combiner"], f("ambient_nits", "100"))],
  display: [f("kind", "any", { options: ["any", "oled", "lcd", "microled", "dlp", "lcos"] }), f("fov_deg", "40"), f("pixels_per_degree", "30"), f("light_share", "0.125"), f("nits_at_eye", "100")],
  overlay: [f("prediction", "1", { check: true }), f("latency_ms", "30"), f("object_m", "1"), f("image_m", "2"), f("head_dps", "60"), f("angle_sd_deg", "0.1"), f("place_sd_mm", "2"), f("eye_sd_mm", "1"), f("distortion_px", "0.5"), f("fov_h_deg", "40"), f("fov_v_deg", "25"), f("width", "1920"), f("height", "1080"), f("count", "20"), f("aim_sd_px", "3"), f("points", "", { rows: 5 }), f("seed", "0")],
  track: [f("seconds", "20"), f("rate_hz", "200"), f("camera_hz", "30"), f("swing_deg", "35"), f("gyro_noise_dps", "0.01"), f("gyro_bias_dps", "0.5"), f("pixel_sd", "0.5"), f("camera_fov_deg", "90"), f("camera_px", "640"), f("markers", "24"), f("blind_from_s", "8"), f("blind_for_s", "3"), f("latency_ms", "30"), f("seed", "0")],
  microphones: [f("layout", "endfire", { options: ["endfire", "broadside", "circle"] }), f("method", "super", { options: ["super", "sum"] }), f("count", "4"), f("spacing_mm", "20"), f("talker_deg", "0"), f("noise", "diffuse", { options: ["diffuse", "point"] }), f("snr_db", "0"), f("seconds", "4"), f("seed", "0")],
  speaker: [f("fs_hz", "180"), f("qts", "0.7"), f("qes", "0.8"), f("vas_l", "0.05"), f("box_l", "0.03"), f("area_cm2", "8"), f("xmax_mm", "1"), f("power_w", "0.1"), f("distance_m", "0.05")],
  radio: [f("link", "ble", { options: ["ble", "wifi", "lora"] }), f("distance_m", "10"), f("place", "office", { options: ["free", "outdoor", "indoor_open", "office", "building"] }), f("tx_dbm", ""), f("tx_dbi", "0"), f("rx_dbi", "0"), f("body_db", "5"), f("wall_db", "0"), f("fade_db", "10"), f("tx_h_m", "1.7"), f("rx_h_m", "1.7"),
    ...at(["wifi"], f("band_ghz", "2.4", { options: ["2.4", "5"] }), f("bandwidth_mhz", "20", { options: ["20", "40", "80"] })),
    ...at(["lora"], f("lora_mhz", "868", { options: ["433", "868", "915"] }), f("lora_khz", "125", { options: ["125", "250", "500"] }), f("payload", "20"), f("interval_s", "60"))],
  fit: [f("ipd_mm", "58 70", { list: true }), f("eyebox_mm", "5"), f("circumference_mm", "520 620", { list: true }), f("mass_g", "350"), f("forward_mm", "60"), f("head_kg", "4.5"), f("body_kg", "")],
  surroundings: [f("temperature_c", "33"), f("humidity", "60"), f("noise_dba", "91"), f("co_ppm", "12"), f("co2_ppm", "900"), f("h2s_ppm", ""), f("oxygen_percent", "20.9"), f("pm25_ug_m3", "22")],
};
/** Choices that are numbers in the request. */
const NUMERIC = new Set(["bandwidth_mhz", "lora_mhz", "lora_khz"]);
/** Choices shown as they are, without a translated label. */
export const plain = (x: Field) => NUMERIC.has(x.key) || x.key === "band_ghz" || x.key === "glass";
export const visible = (m: Mode, first: string) => SPEC[m].filter((x) => !x.when || x.when.includes(first));

/** What a form sends, or the field that does not fit. */
export function bodyOf(m: Mode, value: (f: Field) => string): { body: Data } | { wrong: Field } {
  const body: Data = {}, first = value(SPEC[m][0]!);
  for (const x of visible(m, first)) {
    const raw = value(x).trim();
    if (x.check) { body[x.key] = raw === "1"; continue; }
    if (raw === "") continue;
    if (x.rows || x.list) {
      const rows = raw.split("\n").filter((l) => l.trim()).map((l) => l.trim().split(/[\s,;]+/).map(Number));
      if (rows.some((r) => r.length !== (x.rows ?? 2) || r.some((n) => !Number.isFinite(n)))) return { wrong: x };
      body[x.key] = x.rows ? rows : rows[0];
    } else if (x.options && !NUMERIC.has(x.key)) body[x.key] = raw;
    else { const n = Number(raw); if (!Number.isFinite(n)) return { wrong: x }; body[x.key] = n; }
  }
  return { body };
}

type Head = [path: string, unit: string, bad?: (v: number) => boolean];
export const HEADS: Record<Mode, Head[]> = {
  optics: [["fov_deg.horizontal", "°"], ["fov_deg.vertical", "°"], ["pixels_per_degree", "px/°", (v) => v < 15], ["eyebox.wide_mm", "mm", (v) => v < 4], ["eyebox.high_mm", "mm", (v) => v < 4], ["light.to_eye_nits", "cd/m²"], ["light.contrast_ratio", ": 1", (v) => v < 1.5], ["distortion.largest_radial_percent", "%"], ["distortion.stretch_percent", "%", (v) => Math.abs(v) > 5], ["distortion.after_correction_px", "px", (v) => v > 1], ["eye_clearance_mm", "mm", (v) => v < 12], ["lens.mass_g", "g"]],
  display: [["wanted_pixels", "px"], ["fitting", ""]],
  overlay: [["budget.total_px", "px"], ["budget.total_deg", "°"], ["budget.total_mm", "mm"], ["view.rms_px", "px"], ["view.largest_px", "px"], ["alignment.fit_rms_px", "px"], ["alignment.new_points_rms_px", "px"], ["budget.depth_conflict_dioptres", "D", (v) => v > 0.3]],
  track: [["rms_deg.fused", "°"], ["rms_deg.camera_only", "°"], ["rms_deg.gyro_only", "°"], ["place_rms_mm.fused", "mm"], ["late_deg.as_is", "°"], ["late_deg.predicted", "°"], ["markers_seen", ""]],
  microphones: [["one_mic_db", "dB"], ["array_db", "dB"], ["both_db", "dB"], ["total_gain_db", "dB"], ["alias_free_hz", "Hz"]],
  speaker: [["box.resonance_hz", "Hz"], ["box.q", ""], ["box.f3_hz", "Hz"], ["box.sensitivity_db", "dB"], ["speech_level_db", "dB"], ["travel_limited_below_hz", "Hz"], ["safe_hours", "h", (v) => v < 8]],
  radio: [["received_dbm", "dBm"], ["path_db", "dB"], ["eirp_dbm", "dBm"], ["best_kbps", "kbit/s"], ["longest_m", "m"], ["reliable", "%"]],
  fit: [["people.men.both", "%", (v) => v < 0.9], ["people.women.both", "%", (v) => v < 0.9], ["torque_nm", "N·m"], ["neck_load_ratio", "×"], ["counterweight_g_at_100mm", "g"]],
  surroundings: [["safe_hours", "h", (v) => v < 8]],
};
export const headKey = (path: string) => `hs.h.${path}` as MessageKey;

export interface Plot { id: string; title: MessageKey; unit: string; x: string; series: Series[]; marks?: Mark[] }
const log = (v: number[]) => v.map((x) => Math.log10(Math.max(x, 1e-9)));
export function plots(m: Mode, d: Data, name: (k: MessageKey) => string): Plot[] {
  const one = (label: MessageKey, x: number[], y: number[], dashed = false): Series => ({ name: name(label), x, y, dashed });
  if (m === "optics") {
    const a = list(d, "field.angle_deg"), pixel = Number(pick(d, "pixel_arcmin"));
    return [{ id: "blur", title: "hs.c.blur", unit: "′", x: "°", series: [one("hs.c.blur", a, list(d, "field.blur_arcmin")), one("hs.c.pixel", a, a.map(() => pixel), true)] },
      { id: "colour", title: "hs.c.colour", unit: "px", x: "°", series: [one("hs.c.colour", a, list(d, "field.colour_px"))] },
      { id: "through", title: "hs.c.through", unit: "%", x: "°", series: [one("hs.c.through", a, list(d, "field.through").map((v) => v * 100))] }];
  }
  if (m === "track") {
    const t = list(d, "t"), blind = d.blind_s as [number, number] | null, marks = blind ? [{ x: blind[0], label: name("hs.c.blind") }, { x: blind[1], label: name("hs.c.sees") }] : undefined, look = (k: string, i: number) => (pick(d, k) as [number, number][]).map((p) => p[i]!);
    return [{ id: "fused", title: "hs.c.error", unit: "°", x: "s", marks, series: [one("hs.c.fused", t, list(d, "error_deg.fused")), one("hs.c.camera", list(d, "camera.t"), list(d, "camera.deg"), true)] },
      { id: "gyro", title: "hs.c.gyro", unit: "°", x: "s", series: [one("hs.c.gyro", t, list(d, "error_deg.gyro_only"))] },
      { id: "yaw", title: "hs.c.yaw", unit: "°", x: "s", series: [one("hs.c.real", t, look("yaw_pitch_deg", 0)), one("hs.c.shown", t, look("shown_deg", 0), true)] },
      { id: "pitch", title: "hs.c.pitch", unit: "°", x: "s", series: [one("hs.c.real", t, look("yaw_pitch_deg", 1)), one("hs.c.shown", t, look("shown_deg", 1), true)] }];
  }
  if (m === "microphones") return [{ id: "directivity", title: "hs.c.directivity", unit: "dB", x: "log₁₀ Hz", series: [one("hs.c.directivity", log(list(d, "f_hz")), list(d, "directivity_db"))] }];
  if (m === "speaker") { const x = log(list(d, "f_hz")); return [{ id: "level", title: "hs.c.level", unit: "dB", x: "log₁₀ Hz", marks: [{ x: Math.log10(300), label: "300" }, { x: Math.log10(3400), label: "3400" }], series: [one("hs.c.level", x, list(d, "level_db")), one("hs.c.travel", x, list(d, "travel_level_db").map((v, i) => Math.min(v, Math.max(...list(d, "level_db")) + 15, list(d, "level_db")[i]! + 40)), true)] }]; }
  return [];
}

export type Grid = [number, number][][];
/** Place on the display (mm) at column c and row r (fractions of the grid) of a map of directions. */
export function between(g: Grid, c: number, r: number): [number, number] {
  const n = g.length - 1, i = Math.min(n - 1, Math.max(0, Math.floor(c))), j = Math.min(n - 1, Math.max(0, Math.floor(r))), u = c - i, v = r - j;
  const mix = (k: 0 | 1) => (g[j]![i]![k] * (1 - u) + g[j]![i + 1]![k] * u) * (1 - v) + (g[j + 1]![i]![k] * (1 - u) + g[j + 1]![i + 1]![k] * u) * v;
  return [mix(0), mix(1)];
}
