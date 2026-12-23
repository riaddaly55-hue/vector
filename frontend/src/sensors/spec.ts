/** Inputs, headline values and charts of each view of the sensors workspace. */
import type { MessageKey } from "../i18n/messages";
import type { Mark, Series } from "../flight/LineChart";

export type Data = Record<string, unknown>;
export const MODES = ["coverage", "camera", "thermal", "range", "imu", "fuse", "calibrate", "diagnostics", "environment", "choose", "budget", "filter", "library"] as const;
export type Mode = (typeof MODES)[number];
export interface Field {
  key: string; init: string; label: MessageKey;
  /** values to choose from, each with its label or the value itself */
  options?: string[]; numeric?: boolean; check?: boolean; text?: boolean;
  /** numbers per line of a text area; `list`: one line of any number of values */
  rows?: number; list?: boolean;
  /** sensors of this kind from the library may be chosen */
  part?: string;
  /** shown only when the first field has one of these values */
  when?: string[];
}
const f = (key: string, init: string, more: Partial<Field> = {}): Field => ({ key, init, label: `sn.f.${key}` as MessageKey, ...more });
const at = (when: string[], ...fields: Field[]) => fields.map((x) => ({ ...x, when }));

export const SPEC: Record<Exclude<Mode, "library">, Field[]> = {
  coverage: [f("area_m", "8 6", { list: true }), f("part", "ov5647", { part: "camera tof lidar ultrasonic thermal" }), f("count", "3"), f("overlap", "1", { options: ["1", "2", "3"], numeric: true }), f("mount_height_m", "2.6"), f("height_m", "0"), f("far_m", ""), f("step_m", "0.1"), f("boxes", "3 2 2 0.6 1.8 0\n5.6 4 0.6 2 1.8 0", { rows: 6 })],
  camera: [f("part", "imx219", { part: "camera" }), f("distance_m", "2"), f("target_m", "0.1"), f("lux", "300"), f("exposure_ms", "10"), f("speed_mps", "0"), f("distortion", "-0.12 0.02", { list: true }), f("width", ""), f("height", ""), f("pixel_um", ""), f("focal_mm", ""), f("f_number", "")],
  thermal: [f("part", "lepton35", { part: "thermal" }), f("distance_m", "6"), f("target_m", "0.5"), f("target_c", "37"), f("around_c", "20"), f("emissivity", "0.95"), f("air", "1"), f("frames", "1"), f("netd_mk", ""), f("h_fov_deg", ""), f("width", ""), f("height", ""), f("f_number", "")],
  range: [f("method", "ultrasonic", { options: ["tof", "lidar", "ultrasonic", "radar"] }), f("part", "hcsr04", { part: "tof lidar ultrasonic radar" }), f("distance_m", "3"),
    ...at(["tof", "lidar"], f("reflectance", "0.5")),
    ...at(["tof"], f("freq_mhz", "20"), f("second_freq_mhz", ""), f("signal_e", "200000"), f("ambient_e", "50000"), f("demodulation", "0.7")),
    ...at(["lidar"], f("peak_w", "75"), f("pulse_ns", "5"), f("aperture_mm", "25"), f("wavelength_nm", "905"), f("sun_klux", "0"), f("extinction_per_km", "0.1"), f("h_step_deg", "0.2"), f("v_step_deg", "2")),
    ...at(["ultrasonic"], f("freq_khz", "40"), f("source_db", "117"), f("floor_db", "45"), f("target_db", "0"), f("air_c", "20"), f("humidity", "50"), f("face_mm", "13")),
    ...at(["radar"], f("freq_ghz", "77"), f("bandwidth_mhz", "1000"), f("power_dbm", "12"), f("rcs_m2", "1"), f("chirp_us", "40"), f("chirp_period_us", "60"), f("chirps", "128"), f("antennas", "8"), f("noise_figure_db", "14"))],
  imu: [f("part", "mpu6050", { part: "imu" }), f("magnetometer", "1", { check: true }), f("seconds", "60"), f("rate_hz", "100"), f("acceleration", "0.5"), f("gyro_bias_dps", "0.3"), f("gyro_drift_dph", ""), f("magnetic_error_deg", "1"), f("gyro_noise_dps", ""), f("acc_noise_ug", ""), f("seed", "0")],
  fuse: [f("sensors", "ultrasonic 0.03 15 0.05 4 0.05\nToF 0.015 30 0.05 3.5 0.01\nradar 0.06 20 0.3 20 0", { rows: 6 }), f("near_m", "0.6"), f("far_m", "5", { label: "sn.f.farthest" }), f("period_s", "10"), f("seconds", "20"), f("seed", "0")],
  calibrate: [f("kind", "camera", { options: ["camera", "accelerometer", "magnetometer"] }),
    ...at(["camera"], f("views", "10"), f("noise", "0.2"), f("width", "1280"), f("height", "960"), f("focal_px", "1000"), f("distortion", "-0.25 0.08", { list: true }), f("radial_terms", "2")),
    ...at(["accelerometer", "magnetometer"], f("readings", "", { rows: 3 })), f("seed", "0")],
  diagnostics: [f("kind", "bearing", { options: ["bearing", "vibration", "current", "voltage"] }),
    ...at(["bearing"], f("fault", "outer_race", { options: ["none", "outer_race", "inner_race", "ball", "cage"] }), f("rpm", "1800"), f("balls", "9"), f("ball_mm", "7.94"), f("pitch_mm", "39.04"), f("contact_deg", "0"), f("band_hz", "2000 4000", { list: true })),
    ...at(["bearing", "vibration"], f("machine", "medium", { options: ["medium", "large"] }), f("support", "rigid", { options: ["rigid", "flexible"] }), f("rate_hz", "12000"), f("acceleration_list", "", { list: true })),
    ...at(["current"], f("current_a", "5"), f("full_a", "10"), f("shunt_mohm", "5"), f("gain", "50"), f("offset_uv", "25")),
    ...at(["voltage"], f("max_v", "30"), f("top_kohm", "100"), f("bottom_kohm", "10"), f("cap_nf", "100")),
    ...at(["current", "voltage"], f("vref", "3.3"), f("bits", "12"), f("tolerance", "0.01"))],
  environment: [f("quantity", "humidity", { options: ["humidity", "pressure", "rtd", "thermocouple", "thermistor", "gas", "particles"] }),
    ...at(["humidity", "rtd", "thermocouple", "thermistor", "gas"], f("temperature_c", "25")),
    ...at(["humidity"], f("humidity", "50"), f("board_warmer_k", "0")),
    ...at(["pressure", "gas"], f("hpa", "1000")), ...at(["pressure"], f("sea_hpa", "1013.25"), f("noise_pa", "0.2")),
    ...at(["rtd", "thermistor"], f("ohm", "")), ...at(["rtd"], f("grade", "B", { options: ["AA", "A", "B", "C"] }), f("lead_ohm", "0")),
    ...at(["thermocouple"], f("mv", ""), f("cold_junction_c", "25")), ...at(["thermistor"], f("r0", "10000"), f("beta", "3950")),
    ...at(["rtd", "thermistor"], f("current_ma", "0.1"), f("dissipation_mw_k", "2")),
    ...at(["gas"], f("ppm", "1000"), f("path_mm", "50"), f("molar_g", "44.01")),
    ...at(["particles"], f("counts_cm3", "30 8 1.5 0.05", { list: true }), f("edges_um", "0.3 0.5 1 2.5 10", { list: true }), f("density", "1.65"), f("seconds", "10"))],
  choose: [f("quantity", "distance", { options: ["distance", "temperature", "humidity", "pressure", "gas", "particles", "rotation", "acceleration", "magnetic", "current"] }), f("value", "3"), f("least", ""), f("error", "0.03"), f("rate_hz", ""), ...at(["distance"], f("view_deg", ""))],
  budget: [f("reading", "25"), f("unit", "°C", { text: true }), f("parts", "accuracy 0.1 limits value\ndrift 0.005 limits kelvin\nnoise 0.05 sd value average\nstep 0.0625 step value", { rows: 5 }), f("kelvin", "10"), f("samples", "1"), f("allowed", "0.2")],
  filter: [f("kind", "lowpass", { options: ["lowpass", "highpass", "bandpass", "notch"] }), f("rate_hz", "1000"), f("cut_hz", "20"), ...at(["bandpass"], f("top_hz", "60")), ...at(["lowpass", "highpass", "bandpass"], f("order", "4")), ...at(["notch"], f("quality", "10")), f("both_ways", "0", { check: true }), f("signal_hz", "5"), f("hum_hz", "50"), f("values_list", "", { list: true })],
};
export const visible = (m: Exclude<Mode, "library">, first: string) => SPEC[m].filter((x) => !x.when || x.when.includes(first));

export const pick = (d: unknown, path: string): unknown => path.split(".").reduce<unknown>((o, k) => (o !== null && typeof o === "object" ? (o as Data)[k] : undefined), d);
export const list = (d: unknown, path: string) => ((pick(d, path) as (number | null)[] | undefined) ?? []).map((v) => v ?? NaN);

/** What a form sends, or the field that does not fit. */
export function bodyOf(m: Exclude<Mode, "library">, value: (f: Field) => string): { body: Data } | { wrong: Field } {
  const body: Data = {}, first = value(SPEC[m][0]!);
  for (const x of visible(m, first)) {
    const raw = value(x).trim();
    if (raw === "" && x.key !== "boxes" && x.key !== "distortion") continue;
    let v: unknown = raw;
    if (x.check) v = raw === "1";
    else if (x.text) v = raw;
    else if (x.key === "parts") {
      // name, size, shape, per, "average": the name may hold spaces
      const out = raw.split("\n").filter((l) => l.trim()).map((l) => /^(.+?)\s+([\d.eE+-]+)\s+(limits|sd|two_sd|step)\s+(value|reading|kelvin)(\s+average)?$/.exec(l.trim()));
      if (out.some((r) => !r || !Number.isFinite(Number(r[2])))) return { wrong: x };
      v = out.map((r) => ({ name: r![1], size: Number(r![2]), shape: r![3], per: r![4], averages: Boolean(r![5]) }));
    }
    else if (x.list || x.rows) {
      const rows = raw === "" ? [] : raw.split("\n").filter((l) => l.trim()).map((l) => l.trim().split(/[\s,;]+/));
      if (x.key === "sensors") {
        // a name may hold spaces: the numbers are the last five entries
        const out = rows.map((r) => { const n = r.slice(-5).map(Number); return { name: r.slice(0, -5).join(" "), sd_m: n[0], rate_hz: n[1], near_m: n[2], far_m: n[3], false_share: n[4] }; });
        if (out.some((r) => !r.name || Object.values(r).some((n) => typeof n === "number" && !Number.isFinite(n)))) return { wrong: x };
        v = out;
      } else {
        const n = rows.map((r) => r.map(Number));
        if (n.some((r) => r.some((q) => !Number.isFinite(q)) || (x.rows !== undefined && r.length !== x.rows))) return { wrong: x };
        v = x.key === "boxes" ? n.map(([cx, cy, sx, sy, h, yaw]) => ({ centre: [cx, cy, (h ?? 0) / 2], size: [sx, sy, h], yaw_deg: yaw })) : x.rows ? n : n.flat();
      }
    } else if (!x.part && (!x.options || x.numeric)) { v = Number(raw); if (!Number.isFinite(v)) return { wrong: x }; }
    body[x.key.replace(/_list$/, "")] = v;
  }
  return { body };
}

type Head = [path: string, label: MessageKey, unit: string, bad?: (v: unknown) => boolean];
const HEADS: Record<string, Head[]> = {
  coverage: [["share", "sn.h.share", "%"], ["blind_m2", "sn.h.blind", "m²"], ["mean_times", "sn.h.times", "×"], ["share_once", "sn.h.once", "%"]],
  camera: [["fov_deg.horizontal", "sn.h.hfov", "°"], ["fov_deg.vertical", "sn.h.vfov", "°"], ["gsd_mm", "sn.h.gsd", "mm"], ["pixels_on_target", "sn.h.pixels", "px", (v) => Number(v) < 2], ["snr_db", "sn.h.snr", "dB"], ["motion_blur_px", "sn.h.blur", "px", (v) => Number(v) > 1], ["depth_of_field.near_m", "sn.h.near", "m"], ["depth_of_field.far_m", "sn.h.far", "m"], ["saturated", "sn.h.over", "?", (v) => v === true]],
  thermal: [["apparent_c", "sn.h.apparent", "°C"], ["signal_to_noise", "sn.h.ratio", "×", (v) => Number(v) < 5], ["netd_mk", "sn.h.netd", "mK"], ["pixels_on_target", "sn.h.pixels", "px", (v) => Number(v) < 3], ["ranges_m.detection", "sn.h.detect", "m"], ["ranges_m.recognition", "sn.h.recognise", "m"], ["ranges_m.identification", "sn.h.identify", "m"], ["spot_mm", "sn.h.spot", "mm"]],
  tof: [["sd_m", "sn.h.sd", "m"], ["ambiguity_m", "sn.h.unambiguous", "m"], ["reads_m", "sn.h.reads", "m"]],
  lidar: [["snr", "sn.h.ratio", "×", (v) => Number(v) < 5], ["sd_m", "sn.h.sd", "m"], ["max_range_m", "sn.h.max", "m"], ["resolution_m", "sn.h.split", "m"]],
  ultrasonic: [["margin_db", "sn.h.margin", "dB", (v) => Number(v) < 0], ["max_range_m", "sn.h.max", "m"], ["beam_deg", "sn.h.beam", "°"], ["error_per_k", "sn.h.per_k", "m"]],
  radar: [["snr_db", "sn.h.snr", "dB", (v) => Number(v) < 10], ["max_range_m", "sn.h.max", "m"], ["resolution.range_m", "sn.h.split", "m"], ["resolution.speed_mps", "sn.h.speed", "m/s"], ["resolution.max_speed_mps", "sn.h.maxspeed", "m/s"], ["resolution.angle_deg", "sn.h.angle", "°"]],
  imu: [["rms_deg.kalman", "sn.h.kalman", "°"], ["rms_deg.complementary", "sn.h.simple", "°"], ["rms_deg.gyro_only", "sn.h.gyro", "°"], ["bias_left_dps", "sn.h.bias", "°/s"], ["angle_random_walk_deg_rt_h", "sn.h.arw", "°/√h"], ["bias_instability_dph", "sn.h.instability", "°/h"]],
  fuse: [["rms_m", "sn.h.fused", "m"], ["peak_m", "sn.h.peak", "m"], ["refused_share", "sn.h.refused", "%", (v) => Number(v) > 0.15], ["restarts", "sn.h.restarts", "", (v) => Number(v) > 0], ["seen_share", "sn.h.in_reach", "%", (v) => Number(v) < 0.9], ["nis", "sn.h.nis", "", (v) => Number(v) > 1.6 || Number(v) < 0.5]],
  "calibrate.camera": [["rms_px", "sn.h.left", "px", (v) => Number(v) > 1], ["found.fx", "sn.h.fx", "px"], ["found.fy", "sn.h.fy", "px"], ["found.cx", "sn.h.cx", "px"], ["found.cy", "sn.h.cy", "px"], ["fov_deg.horizontal", "sn.h.hfov", "°"]],
  calibrated: [["rms_before", "sn.h.before", ""], ["rms_after", "sn.h.after", ""]],
  bearing: [["found", "sn.h.found", "fault", (v) => v !== null], ["velocity_rms_mm_s", "sn.h.vrms", "mm/s"], ["zone", "sn.h.zone", "", (v) => v === "C" || v === "D"], ["tones.outer_race", "sn.o.outer_race", "Hz"], ["tones.inner_race", "sn.o.inner_race", "Hz"], ["tones.ball", "sn.o.ball", "Hz"], ["tones.cage", "sn.o.cage", "Hz"]],
  vibration: [["velocity_rms_mm_s", "sn.h.vrms", "mm/s"], ["zone", "sn.h.zone", "", (v) => v === "C" || v === "D"]],
  current: [["range_a", "sn.h.full", "A"], ["saturates", "sn.h.saturates", "?", (v) => v === true], ["step_a", "sn.h.step", "A"], ["expanded_a", "sn.h.error95", "A"], ["loss_w", "sn.h.loss", "W"], ["drop_mv", "sn.h.drop", "mV"]],
  voltage: [["at_pin_v", "sn.h.pin", "V"], ["overloads", "sn.h.overloads", "?", (v) => v === true], ["step_v", "sn.h.step", "V"], ["worst_error", "sn.h.worst", "%"], ["source_ohm", "sn.h.source", "Ω"], ["corner_hz", "sn.h.corner", "Hz"]],
  humidity: [["dew_point_c", "sn.h.dew", "°C"], ["g_m3", "sn.h.water", "g/m³"], ["reads_rh", "sn.h.reads_rh", "%RH"]],
  pressure: [["altitude_m", "sn.h.altitude", "m"], ["noise_m", "sn.h.noise_m", "m"], ["m_per_hpa", "sn.h.weather", "m"]],
  rtd: [["celsius", "sn.h.celsius", "°C"], ["ohm", "sn.h.ohm", "Ω"], ["tolerance_k", "sn.h.tolerance", "K"], ["self_heating_k", "sn.h.heating", "K"], ["lead_error_k", "sn.h.lead", "K"]],
  thermocouple: [["celsius", "sn.h.celsius", "°C"], ["mv", "sn.h.mv", "mV"], ["uv_per_k", "sn.h.slope", "µV/K"], ["tolerance_k", "sn.h.tolerance", "K"]],
  thermistor: [["celsius", "sn.h.celsius", "°C"], ["ohm", "sn.h.ohm", "Ω"], ["percent_per_k", "sn.h.slope", "%/K"], ["self_heating_k", "sn.h.heating", "K"]],
  gas: [["absorbed", "sn.h.absorbed", "%"], ["mg_m3", "sn.h.mass", "mg/m³"]],
  choose: [["fitting", "sn.h.fitting", "", (v) => v === 0], ["maybe", "sn.h.maybe", ""]],
  budget: [["expanded", "sn.h.error95", ""], ["enough", "sn.h.enough", "?", (v) => v === false], ["combined_sd", "sn.h.sd", ""], ["worst", "sn.h.worst", ""], ["floor", "sn.h.floor", ""]],
  filter: [["signal_gain", "sn.h.signal_left", "%", (v) => Number(v) < 0.7], ["signal_delay_ms", "sn.h.delay", "ms"], ["noise_left", "sn.h.noise_left", "%"], ["fold_hz", "sn.h.fold", "Hz"]],
  particles: [["pm1", "sn.h.pm1", "µg/m³"], ["pm2_5", "sn.h.pm25", "µg/m³"], ["pm10", "sn.h.pm10", "µg/m³"], ["coincidence", "sn.h.hidden", "%"]],
};
/** The kind of result: the mode, or the chosen method within it. */
export function kindOf(m: Mode, first: string): string {
  if (m === "calibrate") return first === "camera" ? "calibrate.camera" : "calibrated";
  return m === "range" || m === "diagnostics" || m === "environment" ? first : m;
}
export const headsOf = (m: Mode, first: string): Head[] => HEADS[kindOf(m, first)] ?? [];
export const headKinds = Object.keys(HEADS);

export interface Plot { id: string; title: MessageKey; unit: string; x: string; series: Series[]; marks?: Mark[] }
const log = (v: number[]) => v.map((x) => Math.log10(Math.max(x, 1e-12)));
/** Charts of a result; `name` turns a label key into words. */
export function plots(m: Mode, first: string, d: Data, name: (k: MessageKey) => string): Plot[] {
  const one = (label: MessageKey, x: number[], y: number[], dashed = false): Series => ({ name: name(label), x, y, dashed });
  if (m === "camera") return [{ id: "snr", title: "sn.c.snr", unit: "dB", x: "log₁₀ lux", series: [one("sn.c.snr", log(list(d, "snr_curve.lux")), list(d, "snr_curve.snr_db"))] }];
  if (m === "thermal") { const x = list(d, "probability.distance_m"); return [{ id: "chance", title: "sn.c.chance", unit: "", x: "m", series: [one("sn.h.detect", x, list(d, "probability.detection")), one("sn.h.recognise", x, list(d, "probability.recognition"), true)] }, { id: "netd", title: "sn.h.netd", unit: "mK", x: "°C", series: [one("sn.h.netd", list(d, "netd_curve.scene_c"), list(d, "netd_curve.netd_mk"))] }]; }
  if (m === "range") { const y = list(d, "curve.value"), k = pick(d, "curve.name"), lg = k === "snr"; const label = (k === "error_mm" ? "sn.h.sd" : k === "margin_db" ? "sn.h.margin" : k === "snr" ? "sn.h.ratio" : "sn.h.snr") as MessageKey; return [{ id: "range", title: label, unit: k === "error_mm" ? "mm" : lg ? "log₁₀" : "dB", x: "m", series: [one(label, list(d, "curve.distance_m"), lg ? log(y) : y)] }]; }
  if (m === "imu") { const t = list(d, "t"); return [{ id: "error", title: "sn.c.error", unit: "°", x: "s", series: [one("sn.h.kalman", t, list(d, "error_deg.kalman")), one("sn.h.simple", t, list(d, "error_deg.complementary"), true)] }, { id: "gyro", title: "sn.h.gyro", unit: "°", x: "s", series: [one("sn.h.gyro", t, list(d, "error_deg.gyro_only"))] }, { id: "allan", title: "sn.c.allan", unit: "log₁₀ °/h", x: "log₁₀ s", series: [one("sn.c.allan", log(list(d, "allan.tau_s")), log(list(d, "allan.dev_dph")))] }]; }
  if (m === "diagnostics" && (first === "bearing" || first === "vibration")) {
    const tone = pick(d, "tones") as Record<string, number>, out: Plot[] = [];
    if (pick(d, "envelope")) out.push({ id: "envelope", title: "sn.c.envelope", unit: "m/s²", x: "Hz", series: [one("sn.c.envelope", list(d, "envelope.hz"), list(d, "envelope.amplitude"))], marks: d.found ? [{ x: tone[String(d.found)] ?? 0, label: name(`sn.o.${String(d.found)}` as MessageKey) }] : undefined });
    return [...out, { id: "spectrum", title: "sn.c.spectrum", unit: "m/s²", x: "Hz", series: [one("sn.c.spectrum", list(d, "spectrum.hz"), list(d, "spectrum.amplitude"))] }, { id: "wave", title: "sn.c.wave", unit: "m/s²", x: "s", series: [one("sn.c.wave", list(d, "wave.t"), list(d, "wave.acc"))] }];
  }
  if (m === "budget") return [{ id: "samples", title: "sn.c.samples", unit: String(d.unit), x: "log₁₀", series: [one("sn.h.error95", log(list(d, "by_samples.n")), list(d, "by_samples.expanded"))] }];
  if (m === "filter") {
    const x = log(list(d, "response.hz"));
    return [{ id: "wave", title: "sn.c.filtered", unit: "", x: "s", series: [one("sn.k.raw", list(d, "t"), list(d, "raw"), true), one("sn.c.filtered", list(d, "t"), list(d, "filtered"))] },
      { id: "gain", title: "sn.c.gain", unit: "dB", x: "log₁₀ Hz", series: [one("sn.c.gain", x, list(d, "response.db").map((v) => Math.max(v, -80)))] },
      { id: "delay", title: "sn.h.delay", unit: "ms", x: "log₁₀ Hz", series: [one("sn.h.delay", x, list(d, "response.delay_ms"))] }];
  }
  if (pick(d, "curve")) { const lx = String(pick(d, "curve.x_name")), ly = String(pick(d, "curve.y_name")), units: Record<string, [MessageKey, string]> = { ohm: ["sn.h.ohm", "Ω"], mv: ["sn.h.mv", "mV"], dew_point_c: ["sn.h.dew", "°C"], altitude_m: ["sn.h.altitude", "m"], absorbed_percent: ["sn.h.absorbed", "%"], error_percent: ["sn.h.error95", "%"] }, ux: Record<string, string> = { celsius: "°C", rh: "%RH", hpa: "hPa", ppm: "ppm", current_a: "A" }; const [label, unit] = units[ly]!; return [{ id: "curve", title: label, unit, x: ux[lx] ?? "", series: [one(label, list(d, "curve.x"), list(d, "curve.y"))] }]; }
  return [];
}
