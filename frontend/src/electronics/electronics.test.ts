import { describe, expect, it } from "vitest";
import { parseCommand } from "../components/shell/command";
import { electronicsAr, electronicsEn } from "../i18n/electronicsMessages";
import { si } from "./Schematic";
import { drawing, levels, type PartRow } from "./schematicMath";
import { bodyOf, EXAMPLES, HEADS, MODES, SPEC, START } from "./spec";

const words = electronicsEn as Record<string, string>;
const DIVIDER: PartRow[] = [{ name: "V1", kind: "V", nodes: ["in", "0"], label: "12 V" }, { name: "R1", kind: "R", nodes: ["in", "out"], label: "1 kΩ" }, { name: "R2", kind: "R", nodes: ["out", "0"], label: "2 kΩ" }];
describe("electronics lab", () => {
  it("has words for every field, choice and value in both languages", () => {
    for (const m of MODES) {
      expect(words[`ec.mode.${m}`]).toBeTruthy();
      for (const f of SPEC[m]) { expect(words[`ec.f.${f.key}`], f.key).toBeTruthy(); for (const o of f.options ?? []) expect(words[`ec.o.${o}`], o).toBeTruthy(); }
      for (const [path] of HEADS[m]) expect(words[`ec.h.${path}`], path).toBeTruthy();
      for (const [k, set] of Object.entries(START[m] ?? {})) for (const key of Object.keys(set)) expect(SPEC[m].some((f) => f.key === key), `${k}.${key}`).toBe(true);
    }
    for (const [k, v] of Object.entries(electronicsAr)) expect(v, k).toMatch(/[\u0600-\u06ff]/);
  });
  it("sends the circuit as typed and leaves out what does not belong", () => {
    const { body } = bodyOf("circuit", (f) => (f.key === "output" ? " out " : f.init)) as { body: Record<string, unknown> };
    expect(body).toEqual({ circuit: EXAMPLES.buck!.text, analysis: "time", output: "out" });
    expect(bodyOf("firmware", (f) => (f.key === "mode" ? "monitor" : f.init))).not.toHaveProperty("body.target");
  });
  it("draws the highest voltage on top and joins what meets", () => {
    const d = drawing(DIVIDER, { in: 12, out: 8 });
    expect(d.rails.map((r) => r.node)).toEqual(["in", "out", "0"]);
    expect(d.parts.map((p) => p.down)).toEqual([true, true, true]);
    // no line runs through a symbol: the source spans two gaps and stands in the upper one
    expect(d.parts[0]!.at).toBe(d.parts[1]!.at);
    expect(d.dots).toHaveLength(0);
    expect(drawing([...DIVIDER, { name: "R3", kind: "R", nodes: ["out", "0"], label: "" }], { in: 12, out: 8 }).dots).toHaveLength(2);
    expect(levels({ v: { a: [0, 0, 4, 6] } }, ["a"])).toEqual({ a: 5 });
  });
  it("writes values with their prefix", () => {
    expect([si(0.0123, "A"), si(4700, "Ω"), si(0, "W"), si(2.5e-7, "A")]).toEqual(["12.3 mA", "4.7 kΩ", "0 W", "250 nA"]);
  });
  it("opens by name", () => {
    expect(parseCommand("open electronics lab")).toEqual({ kind: "electronics" });
    expect(parseCommand("افتح مختبر الإلكترونيات")).toEqual({ kind: "electronics" });
  });
});
