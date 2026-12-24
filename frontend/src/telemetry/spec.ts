/** Forms of the telemetry workspace: whether a link carries the data, and whether a tag on a display stays put. */
import type { MessageKey } from "../i18n/messages";
import { at, f, fill, type Field, type Head, type Plot } from "../lab/form";
import type { Data } from "../sensors/spec";

export const MODES = ["live", "link", "display"] as const;
export type Mode = (typeof MODES)[number];
const way = (kind: string, rate: string): Field[] => [
  f("kind", kind, { options: ["serial", "radio"] }), f("rate_hz", rate), ...at(["serial"], f("baud", "115200"), f("bit_error", "0")),
  ...at(["radio"], f("loss", "0.02"), f("burst", "1"), f("jitter_ms", "4")), f("delay_ms", "5"),
];
export const SPEC: Record<Mode, Field[]> = {
  live: [],
  link: [...way("radio", "100"), f("channels", "8"), f("seconds", "60"), f("buffer_ms", "50"), f("timeout_ms", "200"), f("seed", "1")],
  display: [...way("radio", "100"), f("show_hz", "60"), f("show_ms", "12"), f("ahead", "1", { check: true }), f("fov_deg", "30"), f("pixels", "1280"), f("allowed_deg", "0.5"), f("seed", "1")],
};
export const bodyOf = (m: Mode, value: (f: Field) => string) => fill(SPEC[m], value);
export const HEADS: Record<Mode, Head[]> = {
  live: [],
  link: [["useful", "%", (v) => v < 0.95], ["lost", "%"], ["lost_theory", "%"], ["load", "%", (v) => v > 0.8], ["delay_ms.p50", "ms"], ["delay_ms.p99", "ms"], ["longest_gap_ms", "ms"], ["outages", "", (v) => v > 0], ["damaged", ""], ["bits_per_s", "bit/s"], ["rate_most_hz", "Hz"], ["clock_ppm", "ppm"]],
  display: [["delay_ms", "ms"], ["p95_px", "px"], ["plain_p95_deg", "°"], ["ahead_p95_deg", "°"], ["plain_rms_deg", "°"], ["theory_rms_deg", "°"]],
};
export const SHARE = /^(useful|lost|lost_theory|load)$/;
export function plots(m: Mode, d: Data, name: (k: MessageKey) => string): Plot[] {
  if (m === "link") {
    const h = d.delays as { ms: number[]; count: number[] };
    return [{ id: "delays", title: "tm.p.delays", unit: "", x: "ms", series: [{ name: name("tm.p.frames"), x: h.ms, y: h.count }] }];
  }
  const c = d.course as Record<"t" | "real" | "plain" | "ahead", number[]>, off = (k: "plain" | "ahead") => c[k].map((v, i) => v - c.real[i]!);
  return [
    { id: "angle", title: "tm.p.angle", unit: "°", x: "s", series: [{ name: name("tm.p.real"), x: c.t, y: c.real }, { name: name("tm.p.plain"), x: c.t, y: c.plain, dashed: true }] },
    { id: "off", title: "tm.p.off", unit: "°", x: "s", series: [{ name: name("tm.p.ahead"), x: c.t, y: off("ahead") }, { name: name("tm.p.plain"), x: c.t, y: off("plain"), dashed: true }] },
  ];
}
/** Links to start from in the live view. */
export interface Way { kind: "serial" | "radio"; baud: number; bit_error: number; loss: number; burst: number; delay_ms: number; jitter_ms: number }
export const CLEAN: Way = { kind: "serial", baud: 115200, bit_error: 0, loss: 0, burst: 1, delay_ms: 2, jitter_ms: 0 };
export const WAYS: Record<string, Way> = {
  cable: CLEAN,
  noisy: { ...CLEAN, bit_error: 0.0005 },
  radio: { ...CLEAN, kind: "radio", loss: 0.02, delay_ms: 8, jitter_ms: 4 },
  weak: { ...CLEAN, kind: "radio", loss: 0.35, burst: 25, delay_ms: 60, jitter_ms: 30 },
};
