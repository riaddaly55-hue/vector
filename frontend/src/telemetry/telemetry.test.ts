import { describe, expect, it } from "vitest";
import { parseCommand } from "../components/shell/command";
import { telemetryAr, telemetryEn } from "../i18n/telemetryMessages";
import { bounds, number } from "./draw";
import { Course, Feed, type Event, type Row, type Socket, type Stats } from "./feed";
import { bodyOf, HEADS, MODES, SPEC, WAYS } from "./spec";

const words = telemetryEn as Record<string, string>, stats: Stats = { got: 1, missing: 0, late: 0, again: 0, damaged: 0, outages: 0, longest_ms: 0, share: 0, dropped: 0 };
const data = (now: number, rows: Row[], real?: [number, number]): Extract<Event, { type: "data" }> => ({ type: "data", now, rows, skipped: 0, stale: false, quiet_ms: 5, stats, ...(real ? { real } : {}) });
describe("telemetry", () => {
  it("has words for every field, choice and value in both languages", () => {
    for (const m of MODES) {
      expect(words[`tm.mode.${m}`]).toBeTruthy();
      for (const f of SPEC[m]) { expect(words[`tm.f.${f.key}`], f.key).toBeTruthy(); for (const o of f.options ?? []) expect(words[`tm.o.${o}`], o).toBeTruthy(); }
      for (const [path] of HEADS[m]) expect(words[`tm.h.${path}`], path).toBeTruthy();
    }
    for (const k of Object.keys(WAYS)) expect(words[`tm.w.${k}`], k).toBeTruthy();
    for (const [k, v] of Object.entries(telemetryAr)) expect(v, k).toMatch(/[\u0600-\u06ff]/);
  });
  it("sends only what belongs to the kind of link", () => {
    expect(bodyOf("link", (f) => (f.key === "kind" ? "serial" : f.init))).not.toHaveProperty("body.loss");
    expect(bodyOf("display", (f) => f.init)).toHaveProperty("body.ahead", true);
  });
  it("puts a late frame in its place and keeps the newest as the value", () => {
    const c = new Course();
    c.begin("bench", [{ name: "speed", unit: "rpm", low: 0, high: 10 }]);
    c.take(data(1, [[0.1, 0.2, 0, 0, true, 1], [0.3, 0.4, 0, 0, true, 3], [0.2, 0.5, 9, 0, false, 2]]), 0);
    expect(c.rows.map((r) => r[5])).toEqual([1, 2, 3]);
    expect(c.last![5]).toBe(3);
    expect(c.from(0.15)).toBe(1);
  });
  it("counts what is missing lately, not since the start", () => {
    const c = new Course();
    c.begin("bench", []);
    for (let i = 0; i <= 30; i++) c.take({ ...data(i, []), stats: { ...stats, got: 100 * i, missing: Math.min(i, 10) * 50 } }, 0);
    expect(c.share()).toBe(0);
  });
  it("draws a tag ahead by its turning rate, and not for ever", () => {
    const c = new Course();
    c.begin("head", []);
    c.take(data(1.1, [[1, 1.05, 0, 0, true, 10, 0, 20, 0, 0, 0]], [12, 0]), 0);
    expect(c.off("plain")).toBeCloseTo(2);
    expect(c.off("ahead")).toBeCloseTo(0);
    c.take(data(9, [], [12, 0]), 0);
    expect(c.looks[1]!.ahead[0]).toBeCloseTo(16);
  });
  it("saves names that a table cannot read as a formula, and leaves lost values empty", () => {
    const c = new Course();
    c.begin("device", [{ name: '=HYPERLINK("x")', unit: "", low: 0, high: 1 }]);
    c.take(data(1, [[0.5, 0.6, 1, 0, true, null]]), 0);
    expect(c.csv().split("\n")).toEqual(['"device time s","received s","delay above best ms","state","HYPERLINK(""x"")"', "0.5,0.6,1,0,", ""]);
  });
  it("sends the token as a subprotocol and commands only once the channel is open", () => {
    const sent: string[] = [];
    let kinds: string[] = [], url = "";
    const s = { send: (x: string) => sent.push(x), close: () => undefined, readyState: 1, onopen: null, onmessage: null, onclose: null } as unknown as Socket;
    const f = new Feed(() => undefined, (u, k) => { url = u; kinds = k; return s; });
    f.connect();
    f.send({ cmd: "pair" });
    expect(sent).toEqual([]);
    (s.onmessage as (m: unknown) => void)({ data: JSON.stringify({ type: "ready" }) });
    expect(sent).toEqual(['{"cmd":"pair"}']);
    expect(url).not.toContain("token");
    expect(kinds[1]).toMatch(/^token\./);
  });
  it("shows a steady value as a steady line and rounds by the range", () => {
    expect(bounds([25, 25.01], -40, 200)[1] - bounds([25, 25.01], -40, 200)[0]).toBeCloseTo(1.25, 1);
    expect(bounds([], 0, 5)).toEqual([0, 5]);
    expect([number(2999.6, 6000), number(-0.001, 5), number(47.94, 60)]).toEqual(["3000", "0.00", "47.9"]);
  });
  it("opens by name", () => {
    expect(parseCommand("open telemetry")).toEqual({ kind: "telemetry" });
    expect(parseCommand("افتح القياس عن بعد")).toEqual({ kind: "telemetry" });
  });
});
