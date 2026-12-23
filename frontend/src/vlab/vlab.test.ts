import { describe, expect, it } from "vitest";
import { parseCommand } from "../components/shell/command";
import { vlabAr, vlabEn } from "../i18n/vlabMessages";
import { EXAMPLES, given, GOALS, KINDS, known, paths, results, SOURCE_KINDS, STAGES, study } from "./setup";
import { tone } from "./Surface";

const words = vlabEn as Record<string, string>;
describe("virtual laboratory", () => {
  it("reads the given values and the results of a model", () => {
    const m = "F = 100 [N]\nk=-2.5e3 # stiff\nx = F/k [m]\ndv/dt = -v\nv(0) = 3";
    expect(given(m)).toEqual({ F: 100, k: -2500 });
    expect(results(m)).toEqual(["x", "v", "v.most", "v.least"]);
    expect(paths({ a: 1, b: { c: [2, "x", 4] } })).toEqual({ a: 1, "b.c.0": 2, "b.c.2": 4 });
  });
  it("has examples whose names exist and that can be sent", () => {
    for (const [k, s] of Object.entries(EXAMPLES)) {
      expect(words[`vl.e.${k}`]).toBeTruthy();
      for (const f of s.factors) expect(Object.keys(known(s)), `${k} ${f.name}`).toContain(f.name);
      if (!s.tool) for (const o of s.outputs) expect(results(s.model), `${k} ${o.name}`).toContain(o.name);
      expect(study(s)).toMatchObject({ kind: s.kind, seconds: Number(s.seconds) });
    }
    expect(study(EXAMPLES.beam!).outputs).toEqual([{ name: "bend", most: 4 }, { name: "mass" }]);
    expect(() => study({ ...EXAMPLES.beam!, factors: [{ name: "b", low: "x", high: "1" }] })).toThrow("x");
  });
  it("has words in both languages", () => {
    for (const k of [...KINDS.map((x) => `k.${x}`), ...GOALS.map((x) => `g.${x}`), ...STAGES.map((x) => `s.${x}`), ...SOURCE_KINDS.map((x) => `q.${x}`)]) expect(words[`vl.${k}`], k).toBeTruthy();
    for (const [k, v] of Object.entries(vlabAr)) if (k !== "vl.t.vector") expect(v, k).toMatch(/[\u0600-\u06ff]/);
  });
  it("colours from dark to light", () => {
    const sum = (c: string) => c.match(/\d+/g)!.map(Number).reduce((a, b) => a + b);
    expect([0, 0.2, 0.4, 0.6, 0.8, 1].map((q) => sum(tone(q))).every((v, i, a) => i === 0 || v > a[i - 1]!)).toBe(true);
  });
  it("opens by name", () => {
    expect(parseCommand("open virtual lab")).toEqual({ kind: "vlab" });
    expect(parseCommand("افتح المختبر الافتراضي")).toEqual({ kind: "vlab" });
    expect(parseCommand("open materials test lab")).toEqual({ kind: "testlab" });
  });
});
