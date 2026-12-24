/** Forms of the electronics lab. The examples are generic textbook circuits. */
import type { MessageKey } from "../i18n/messages";
import { at, f, fill, type Field, type Head, type Plot } from "../lab/form";
import type { Data } from "../sensors/spec";

export const MODES = ["circuit", "board", "firmware"] as const;
export type Mode = (typeof MODES)[number];

export const EXAMPLES: Record<string, { text: string; analysis?: string }> = {
  buck: { text: "V1 in 0 12\nS1 in sw 100k 0.42\nD1 0 sw MBR1045\nL1 sw out 47u 5 dcr=0.03\nC1 out 0 100u 16\nR1 out 0 5 10" },
  low_pass: { text: "V1 in 0 0\nR1 in out 1.59k\nC1 out 0 100n", analysis: "frequency" },
  rectifier: { text: "V1 a b sine 17 50\nD1 a p 1N4007\nD2 b p 1N4007\nD3 0 a 1N4007\nD4 0 b 1N4007\nC1 p 0 470u 35\nR1 p 0 100 5" },
  amplifier: { text: "V1 vcc 0 12\nV2 in 0 sine 0.01 1k\nC1 in b 10u\nR1 vcc b 82k\nR2 b 0 15k\nR3 vcc c 4.7k\nR4 e 0 1k\nC3 e 0 100u\nQ1 c b e 2N3904\nC2 c out 10u\nR5 out 0 100k" },
  op_amp: { text: "V1 in 0 sine 0.1 1k\nR1 in m 1k\nR2 m out 10k\nC1 m out 1n\nU1 out 0 m opamp rail=12\nR3 out 0 10k" },
  led: { text: "V1 in 0 5\nR1 in a 180\nD1 a 0 led_red", analysis: "dc" },
  motor_switch: { text: "V1 v 0 12\nV2 g 0 pulse 0 5 20k 0.5\nR2 g 0 10k\nR1 v m 33 5\nL1 m d 1m 3\nD1 d v MBR1045\nM1 d g 0 nmos_logic\nC1 v 0 100u 25" },
};
const text = (init: string) => f("circuit", init, { rows: 2, text: true, short: 9 });
export const SPEC: Record<Mode, Field[]> = {
  circuit: [f("example", "buck", { options: Object.keys(EXAMPLES) }), text(EXAMPLES.buck!.text), f("analysis", "time", { options: ["time", "frequency", "dc"] }), f("output", "", { text: true, list: true }), f("end_s", ""), f("low_hz", "10"), f("high_hz", "1000000")],
  board: [f("example", "amplifier", { options: Object.keys(EXAMPLES).filter((k) => k !== "buck") }), text(EXAMPLES.amplifier!.text), f("output", "", { text: true, list: true }), f("rise_k", "20"), f("copper_oz", "1"), f("seed", "1")],
  firmware: [f("mode", "pid", { options: ["pid", "switch", "monitor"] }), ...at(["pid", "switch"], f("target", "1500")), ...at(["pid"], f("kp", "0.03"), f("ki", "0.4"), f("kd", "0")), ...at(["switch"], f("band", "2")),
    f("zero_v", "0.5"), f("per_volt", "1000"), f("sample_hz", "200"), ...at(["pid", "switch"], f("pwm_hz", "2000")), f("report_hz", "20"), f("gain", "30"), f("tau_s", "0.15"), f("rest", "0"), f("push", "-300"), f("run_s", "3")],
};
export const START: Partial<Record<Mode, Record<string, Record<string, string>>>> = {
  circuit: Object.fromEntries(Object.entries(EXAMPLES).map(([k, e]) => [k, { circuit: e.text, analysis: e.analysis ?? "time", output: "", end_s: "" }])),
  board: Object.fromEntries(Object.entries(EXAMPLES).map(([k, e]) => [k, { circuit: e.text, output: "" }])),
  firmware: {
    pid: { target: "1500", per_volt: "1000", sample_hz: "200", pwm_hz: "2000", gain: "30", tau_s: "0.15", rest: "0", push: "-300", run_s: "3" },
    switch: { target: "60", band: "2", per_volt: "100", sample_hz: "50", pwm_hz: "100", gain: "0.8", tau_s: "1", rest: "20", push: "-5", run_s: "6" },
    monitor: { per_volt: "1000", sample_hz: "200", gain: "0", rest: "1500", tau_s: "0.15", push: "-300", run_s: "2" },
  },
};
export function bodyOf(m: Mode, value: (f: Field) => string): ReturnType<typeof fill> {
  const made = fill(SPEC[m], value);
  if ("wrong" in made) return made;
  const { example: _, ...body } = made.body as Data;
  if (typeof body.output === "string") body.output = body.output.trim();
  if (m === "circuit" && body.analysis !== "frequency") { delete body.low_hz; delete body.high_hz; }
  return { body };
}
export const HEADS: Record<Mode, Head[]> = {
  circuit: [["measured.mean", "V"], ["measured.ripple", "V"], ["measured.rms", "V"], ["measured.peak", "V"], ["given_w", "W"], ["gain_most_db", "dB"], ["low_edge_hz", "Hz"], ["high_edge_hz", "Hz"]],
  board: [["size_mm.0", "mm"], ["size_mm.1", "mm"], ["parts", ""], ["vias", ""], ["track_mm", "mm"]],
  firmware: [["flash", "B"], ["ram", "B"], ["step_us", "µs"], ["load", "%", (v) => v > 0.8], ["end", ""], ["overshoot", "%"]],
};
export const SHARE = /^(load|overshoot)$/;
export const plots = (_m: Mode, _d: Data, _n: (k: MessageKey) => string): Plot[] => [];
